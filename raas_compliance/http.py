"""Polite fetching (rule 5), built on the vendored events_bot Fetcher.

On top of the vendored client (conditional GET, truststore, curl_cffi impersonation, magic-byte and
bot-page rejection, archive-before-parse) this adds:

- a per-host gap from config/hosts.yaml. Default 1.1 s. Hosts that events_bot also polls get 3.0 s;
- the cross-system rule. events_bot paces itself only inside its own process, so before the first
  request to a shared host the tracker waits until no events_bot workflow run is in progress
  (public GitHub Actions API). If events_bot stays busy, shared hosts are skipped for this run;
- a content-type check next to the magic-byte check;
- robots.txt, read once per host per run. A disallowed path is never fetched;
- a hard allowlist for curl_cffi impersonation (hosts that block plain clients only).
"""
from __future__ import annotations

import os
import time
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
import structlog
import yaml

from .settings import CONFIG, USER_AGENT
from .storage import key_for
from .vendor.events_bot.fetch import FetchError, Fetcher
from .vendor.events_bot.models import FetchResult

log = structlog.get_logger()

EVENTS_BOT_RUNS = "https://api.github.com/repos/BAC-Brindco/events-bot/actions/runs?status=in_progress&per_page=50"
# Workflows that poll the shared hosts. `windows.yml` is left out on purpose: its burst jobs sleep for hours
# until a scheduled release window (MPC day 10:00 IST, US prints), far from the tracker's 20:30 IST run.
GATED_WORKFLOWS = (".github/workflows/tick.yml", ".github/workflows/calendars.yml",
                   ".github/workflows/mpc_capture.yml", ".github/workflows/reachability.yml",
                   ".github/workflows/ops.yml")


@dataclass
class HostRule:
    gap: float = 1.1
    impersonate: bool = False
    shared: bool = False          # events_bot polls this host too
    user_agent: str | None = None  # declared UA for hosts that ask for one (sec.gov), never with contact details
    # Operator decision (FLAGS F-21): this host answers every robots.txt request with an error page, so it
    # publishes no readable rules. Unreadable then means "no rules" here. A readable robots.txt is still obeyed.
    robots_unreadable_allow: bool = False


def _ua(r: dict) -> str | None:
    env = r.get("user_agent_env")
    return (os.environ.get(env) if env else None) or r.get("user_agent")


@dataclass
class HostPolicy:
    rules: dict[str, HostRule] = field(default_factory=dict)
    default_gap: float = 1.1
    shared_gap: float = 3.0

    @classmethod
    def load(cls, path: Path = CONFIG / "hosts.yaml") -> "HostPolicy":
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
        pol = cls(default_gap=float(d.get("default_gap", 1.1)), shared_gap=float(d.get("shared_gap", 3.0)))
        for host, r in (d.get("hosts") or {}).items():
            shared = bool(r.get("shared", False))
            gap = float(r.get("gap", pol.shared_gap if shared else pol.default_gap))
            pol.rules[host.lower()] = HostRule(gap=max(gap, 1.0), impersonate=bool(r.get("impersonate", False)),
                                               shared=shared, user_agent=_ua(r),
                                               robots_unreadable_allow=r.get("robots_unreadable") == "allow")
        return pol

    def rule(self, host: str) -> HostRule:
        h = host.lower()
        if h in self.rules:
            return self.rules[h]
        bare = h[4:] if h.startswith("www.") else "www." + h
        return self.rules.get(bare, HostRule(gap=self.default_gap))


class EventsBotGate:
    """Is an events_bot run in progress? Checked through the public Actions API, at most once a minute."""

    def __init__(self, token: str | None = None, max_wait: float = 600.0, poll: float = 20.0,
                 client: httpx.Client | None = None):
        self.http = client or httpx.Client(timeout=15, headers={"Accept": "application/vnd.github+json",
                                                                **({"Authorization": f"Bearer {token}"} if token else {})})
        self.max_wait, self.poll = max_wait, poll
        self._idle_at: float | None = None
        self.blocked = False

    def busy(self) -> bool | None:
        try:
            r = self.http.get(EVENTS_BOT_RUNS)
            if r.status_code != 200:
                return None
            runs = r.json().get("workflow_runs", [])
            return any(x.get("path") in GATED_WORKFLOWS for x in runs)
        except (httpx.HTTPError, ValueError):
            return None

    def wait_idle(self) -> bool:
        """True once events_bot is idle (or the API cannot tell). False if it stayed busy for max_wait."""
        if self.blocked:
            return False
        if self._idle_at is not None and time.monotonic() - self._idle_at < 60:
            return True
        t0 = time.monotonic()
        while True:
            b = self.busy()
            if not b:
                if b is None:
                    log.warning("events_bot_gate_unknown")
                self._idle_at = time.monotonic()
                return True
            if time.monotonic() - t0 > self.max_wait:
                self.blocked = True
                return False
            time.sleep(self.poll)


class SharedHostBusy(Exception):
    pass


class RobotsDisallowed(Exception):
    pass


_CT_OK = {
    "pdf": ("pdf", "octet-stream", "binary", "download", "force"),
    "html": ("html", "text/plain"),
    "xml": ("xml", "rss", "atom"),
    "json": ("json", "javascript", "text/plain"),
}


def content_type_problem(ct: str | None, expect: str) -> str | None:
    if not ct or expect not in _CT_OK:
        return None
    low = ct.lower()
    if expect == "pdf" and "html" in low:
        return f"content-type {ct} where a PDF was expected"
    if expect in ("xml", "json") and "html" in low:
        return f"content-type {ct} where {expect} was expected"
    if expect == "html" and ("pdf" in low or "zip" in low):
        return f"content-type {ct} where HTML was expected"
    return None


class Http:
    def __init__(self, store, db=None, policy: HostPolicy | None = None, gate: EventsBotGate | None = None,
                 transport: httpx.BaseTransport | None = None, check_robots: bool = True):
        self.policy = policy or HostPolicy.load()
        self.gate = gate
        self.store = store
        self.check_robots = check_robots and transport is None
        self.fetcher = Fetcher(db, store, USER_AGENT, min_gap=0.0, transport=transport)
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.requests = 0
        self.robots_reason = ""

    def _robots_ok(self, url: str) -> bool:
        if not self.check_robots:
            return True
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            # Same client, fingerprint and UA as the real requests: a WAF 403 to a plain client must not read as
            # "no robots.txt". 404/410, or a 200 HTML soft 404, means no rules. 401/403/429/5xx (WAF blocks,
            # challenge pages) mean unknown, and unknown is treated as disallowed (rule 5).
            rule = self.policy.rule(p.netloc)
            h = {"User-Agent": rule.user_agent} if rule.user_agent else {}
            rp = urllib.robotparser.RobotFileParser()
            try:
                if rule.impersonate:
                    r = self.fetcher._impersonated("GET", base + "/robots.txt", h, None)
                    status, ctype, body = r.status_code, r.headers.get("content-type", ""), r.content
                else:
                    r = self.fetcher.client.get(base + "/robots.txt", headers=h, timeout=15)
                    status, ctype, body = r.status_code, r.headers.get("content-type", ""), r.content
                self.requests += 1
                self._last[p.netloc.lower()] = time.monotonic()
                if status == 200 and "html" not in ctype.lower():
                    rp.parse(body.decode("utf-8", "replace").splitlines())
                    self._robots[base] = rp
                elif status in (404, 410) or status == 200:
                    # 200 with an HTML page is a soft 404 (common on .gov.in): there is no robots.txt
                    self._robots[base] = "allow"
                else:
                    self._robots[base] = f"robots.txt unreadable (HTTP {status})"
            except Exception as e:  # noqa: BLE001  httpx and curl_cffi raise different trees
                self._robots[base] = f"robots.txt unreadable ({type(e).__name__})"
            if isinstance(self._robots[base], str) and self._robots[base] != "allow" and rule.robots_unreadable_allow:
                log.info("robots_unreadable_allowed", host=p.netloc, why=self._robots[base], flag="F-21")
                self._robots[base] = "allow"
        rp = self._robots[base]
        if rp == "allow":
            return True
        if isinstance(rp, str):
            self.robots_reason = rp
            return False
        ua = self.policy.rule(p.netloc).user_agent or USER_AGENT
        return rp.can_fetch(ua, url)

    def _why_blocked(self) -> str:
        r, self.robots_reason = self.robots_reason or "robots.txt disallows", ""
        return r

    def get(self, url: str, *, source: str, expect: str = "any", conditional: bool = True,
            archive: bool = True, headers: dict | None = None, json_body: dict | None = None) -> FetchResult:
        host = urlparse(url).netloc.lower()
        rule = self.policy.rule(host)
        if rule.shared and self.gate is not None and not self.gate.wait_idle():
            raise SharedHostBusy(f"events_bot busy, shared host {host} skipped this run")
        if not self._robots_ok(url):
            raise RobotsDisallowed(f"{self._why_blocked()} {url}")
        if rule.user_agent:
            headers = {"User-Agent": rule.user_agent, **(headers or {})}
        gap = time.monotonic() - self._last.get(host, 0.0)
        if gap < rule.gap:
            time.sleep(rule.gap - gap)
        try:
            res = self.fetcher.get(url, source_id=source, doc_type=source, expect=expect, conditional=conditional,
                                   archive=archive, headers=headers, json_body=json_body,
                                   impersonate=rule.impersonate)
        finally:
            self._last[host] = time.monotonic()
            self.requests += 1
        if res.not_modified:
            return res
        bad = content_type_problem(res.headers.get("content-type"), expect)
        if bad:
            raise FetchError(url, "bad_content", bad, 200)
        if archive and res.sha256:
            # the vendored fetcher archived the bytes before it stored the validators
            res.headers["x-storage-key"] = key_for(res.sha256)
        return res

    def post_form(self, url: str, data: dict, *, source: str, expect: str = "html", archive: bool = True,
                  headers: dict | None = None) -> FetchResult:
        """Form POST (SEBI listing AJAX, ASP.NET postbacks). Same gate, robots, gap, checks and archive as get()."""
        from .vendor.events_bot.fetch import check_content
        from .vendor.events_bot.timeutil import utcnow
        host = urlparse(url).netloc.lower()
        rule = self.policy.rule(host)
        if rule.shared and self.gate is not None and not self.gate.wait_idle():
            raise SharedHostBusy(f"events_bot busy, shared host {host} skipped this run")
        if not self._robots_ok(url):
            raise RobotsDisallowed(f"{self._why_blocked()} {url}")
        if rule.user_agent:
            headers = {"User-Agent": rule.user_agent, **(headers or {})}
        gap = time.monotonic() - self._last.get(host, 0.0)
        if gap < rule.gap:
            time.sleep(rule.gap - gap)
        h = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
        try:
            if rule.impersonate and self.fetcher.transport is None:
                from curl_cffi import requests as creq
                if self.fetcher._cffi is None:
                    self.fetcher._cffi = creq.Session(impersonate="chrome124")
                r = self.fetcher._cffi.post(url, data=data, headers=h, timeout=self.fetcher.timeout)
                status, rh, content, final = r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content, str(r.url)
            else:
                r = self.fetcher.client.post(url, data=data, headers=h)
                status, rh, content, final = r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content, str(r.url)
        except Exception as e:  # noqa: BLE001  httpx and curl_cffi raise different trees
            raise FetchError(url, "network", f"{type(e).__name__}: {e}"[:300]) from e
        finally:
            self._last[host] = time.monotonic()
            self.requests += 1
        if status != 200:
            raise FetchError(url, "http", f"HTTP {status}", status)
        bad = check_content(content, expect) or content_type_problem(rh.get("content-type"), expect)
        if bad:
            raise FetchError(url, "bad_content", f"{bad}; first bytes {content[:120]!r}", 200)
        res = FetchResult(url=url, final_url=final, status=200, fetched_at=utcnow(),
                          headers={k: v for k, v in rh.items() if k in ("content-type", "date", "server")},
                          content=content)
        if archive:
            res.sha256, key = self.store.put(content)
            res.headers["x-storage-key"] = key
        return res

    def aspnet_postback(self, url: str, fields: dict, *, source: str, expect: str = "html") -> FetchResult:
        """GET an ASP.NET page, carry its hidden state fields, then POST with `fields` (e.g. hdnYear)."""
        first = self.get(url, source=source, expect="html", conditional=False, archive=False)
        state = aspnet_state(first.content)
        return self.post_form(first.final_url or url, {**state, **fields}, source=source, expect=expect)

    def fetch(self, url: str, *, source: str, expect: str = "any", conditional: bool = True,
              form: dict | None = None, aspnet: dict | None = None, headers: dict | None = None) -> FetchResult:
        """One entry point for adapters' listing requests: plain GET, form POST or ASP.NET postback."""
        if aspnet is not None:
            return self.aspnet_postback(url, aspnet, source=source, expect=expect)
        if form is not None:
            return self.post_form(url, form, source=source, expect=expect, headers=headers)
        return self.get(url, source=source, expect=expect, conditional=conditional, headers=headers)

    def close(self) -> None:
        self.fetcher.close()


def aspnet_state(content: bytes) -> dict:
    from selectolax.parser import HTMLParser
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = {}
    for inp in tree.css("input[type=hidden]"):
        name = inp.attributes.get("name")
        if name and (name.startswith("__") or name.startswith("hdn")):
            out[name] = inp.attributes.get("value") or ""
    return out
