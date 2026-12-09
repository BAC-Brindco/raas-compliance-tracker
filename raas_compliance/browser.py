"""Headless Chromium for the two sources whose pages need a browser (MCA, e-Gazette). Nothing else.

    render(url, wait_for=None, timeout=60000, steps=None, download=False) -> bytes

Rules kept here, the same as the plain client (http.py):
- a hard host allowlist. Any other host raises ValueError before a browser starts;
- TLS verification stays on (the context never sets ignore_https_errors);
- robots.txt is read once per host per process (urllib.robotparser) and a disallowed path is never opened;
- a per-host minimum gap of 1.1 s before every navigation and every step that posts back.

`steps` drive an ASP.NET form the way a person would: [{"click": css}, {"select": css, "value": v},
{"fill": css, "value": v}, {"wait_for": css}, {"snapshot": True}, {"pages": css_template, "max": n}].
`pages` clicks pager links (template "a[href*=\\"'Page$${n}'\\"]", "${n}" replaced by 2, 3, ...) until one is missing and
snapshots each page. When more than one snapshot is taken the HTML documents are joined with PAGE_BREAK.

Playwright is an optional extra: `uv sync --extra browser` then `uv run playwright install chromium`.
Tests never import a browser; adapters parse the bytes this returns.
"""
from __future__ import annotations

import time
import urllib.robotparser
from urllib.parse import urlparse

from .settings import USER_AGENT

ALLOWED_HOSTS = frozenset({"www.mca.gov.in", "mca.gov.in", "egazette.gov.in", "www.egazette.gov.in"})
MIN_GAP = 1.1
PAGE_BREAK = b"\n<!--RAAS-PAGE-BREAK-->\n"

_last: dict[str, float] = {}
_robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}


class BrowserUnavailable(RuntimeError):
    pass


def check_host(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or host not in ALLOWED_HOSTS:
        raise ValueError(f"browser refuses {url!r}: only https on {sorted(ALLOWED_HOSTS)}")
    return host


def _pace(host: str, gap: float = MIN_GAP) -> None:
    wait = gap - (time.monotonic() - _last.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    _last[host] = time.monotonic()


def robots_from(status: int, text: str) -> urllib.robotparser.RobotFileParser | None:
    """A parsed robots.txt for a 200 text answer. Anything else (404, an HTML error page) means no rules,
    the same reading as http.py."""
    if status != 200 or text.lstrip().lower().startswith(("<!doctype", "<html")):
        return None
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(text.splitlines())
    return rp


def _robots_ok(ctx, url: str) -> bool:
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        _pace(p.hostname.lower())
        try:
            r = ctx.request.get(base + "/robots.txt", timeout=15000)
            _robots[base] = robots_from(r.status, r.text())
        except Exception:  # noqa: BLE001  network trouble reading robots.txt: treat as no rules
            _robots[base] = None
    rp = _robots[base]
    return True if rp is None else rp.can_fetch(USER_AGENT, url)


def _run_steps(page, host: str, steps: list[dict], timeout: int) -> list[bytes]:
    shots: list[bytes] = []
    for st in steps:
        if "select" in st:
            value = str(st["value"])
            if page.eval_on_selector(st["select"], "e => e.value") == value:
                continue                      # no change event, so no postback to wait for
            if not st.get("postback", True):
                page.select_option(st["select"], value)
                continue
            _pace(host)
            with page.expect_navigation(timeout=timeout, wait_until="load"):
                page.select_option(st["select"], value)
        elif "fill" in st:
            page.fill(st["fill"], str(st["value"]))
        elif "click" in st:
            _pace(host)
            if st.get("navigates", True):
                with page.expect_navigation(timeout=timeout, wait_until="load"):
                    page.click(st["click"])
            else:
                page.click(st["click"])
        elif "wait_for" in st:
            page.wait_for_selector(st["wait_for"], timeout=timeout)
        elif st.get("snapshot"):
            shots.append(page.content().encode("utf-8"))
        elif "pages" in st:
            for n in range(2, int(st.get("max", 20)) + 1):
                link = page.query_selector(st["pages"].replace("${n}", str(n)))
                if link is None:
                    break
                _pace(host)
                with page.expect_navigation(timeout=timeout, wait_until="load"):
                    link.click()
                shots.append(page.content().encode("utf-8"))
        else:
            raise ValueError(f"unknown browser step {st!r}")
    return shots


def render(url: str, *, wait_for: str | None = None, timeout: int = 60000, steps: list[dict] | None = None,
           download: bool = False, headers: dict | None = None) -> bytes:
    """Rendered HTML of `url` after `steps` (or the file bytes when `download` is set)."""
    host = check_host(url)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BrowserUnavailable("playwright is not installed: uv sync --extra browser") from e
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as e:  # noqa: BLE001
            raise BrowserUnavailable(f"chromium did not launch: {e}"[:300]) from e
        try:
            ctx = browser.new_context(user_agent=USER_AGENT, accept_downloads=download,
                                      extra_http_headers=headers or {})
            if not _robots_ok(ctx, url):
                from .http import RobotsDisallowed
                raise RobotsDisallowed(f"robots.txt disallows {url}")
            if download:
                _pace(host)
                r = ctx.request.get(url, timeout=timeout)
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status} for {url}")
                return r.body()
            page = ctx.new_page()
            _pace(host)
            resp = page.goto(url, wait_until="load", timeout=timeout)
            if resp is not None and resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status} for {url}")
            if wait_for:
                page.wait_for_selector(wait_for, timeout=timeout)
            shots = _run_steps(page, host, steps or [], timeout)
            if not shots:
                return page.content().encode("utf-8")
            return PAGE_BREAK.join(shots)
        finally:
            browser.close()


def split_pages(content: bytes) -> list[bytes]:
    return content.split(PAGE_BREAK)
