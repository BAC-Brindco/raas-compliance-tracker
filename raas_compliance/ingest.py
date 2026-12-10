"""Run adapters: listing -> candidates -> one detail fetch per NEW item -> archive -> text -> record.

Network and database live here, parsing lives in the adapters. A source that fails records a health
error and the run moves on. A source whose host events_bot is polling right now is deferred, not failed.
"""
from __future__ import annotations

import difflib
import time
import traceback
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

import structlog

from . import refs
from .adapters.base import Adapter, Candidate, Detail
from .http import Http, RobotsDisallowed, SharedHostBusy
from .vendor.events_bot.fetch import FetchError

log = structlog.get_logger()


@dataclass
class SourceResult:
    source: str
    listed: int = 0
    new: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    deferred: bool = False
    snapshots_changed: int = 0
    out_of_time: bool = False

    def line(self) -> str:
        s = f"{self.source}: listed {self.listed}, new {self.new}, refreshed {self.updated}, skipped {self.skipped}"
        if self.snapshots_changed:
            s += f", changed pages {self.snapshots_changed}"
        if self.deferred:
            s += ", deferred (events_bot busy)"
        if self.out_of_time:
            s += ", stopped at the time budget (the rest next run)"
        if self.errors:
            s += f", errors {len(self.errors)}: {self.errors[0][:160]}"
        return s


@dataclass
class Ctx:
    http: Http
    db: object | None          # raas_compliance.db.Database, or None for a dry parse run
    dry_run: bool = True
    max_details: int = 200     # per source per run, so one bad day cannot hammer a host
    browser: bool = False      # Playwright allowed for this run (MCA and e-Gazette only, rule 5)
    deadline: float | None = None   # time.monotonic() after which no new detail fetch starts

    def out_of_time(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline


def _listing(ctx: Ctx, a: Adapter, chunk: str, url: str, kw: dict, conditional: bool) -> bytes | None:
    """Listing bytes for one chunk, or None when not modified. A chunk that asks for the browser goes to
    Playwright when this run allows it, else to the adapter's plain-client walk of the same form chain.
    Either way the bytes are archived before parsing (rule 5)."""
    if "browser" in kw:
        if ctx.browser:
            from .browser import render
            content = render(url, **kw["browser"])
            ctx.http.store.put(content)
            return content
        walk = getattr(a, "http_listing", None)
        if walk is None:
            raise RuntimeError(f"{a.id} needs the browser step and has no plain-client fallback")
        ministry, ym = chunk.split(":", 1)
        y, m = ym.split("-")
        return walk(ctx.http, ministry, int(m), int(y))
    res = ctx.http.fetch(url, source=a.id, expect=a.listing_expect, conditional=conditional, **kw)
    return None if res.not_modified else res.content


def _known(ctx: Ctx, a: Adapter, c: Candidate) -> bool:
    """Skip the detail fetch when the record is already complete (rule 5: one request per new item)."""
    if ctx.db is None:
        return False
    keys = []
    if c.ref_raw:
        n = refs.normalise(c.ref_raw, issuer=a.issuer, when=c.issue_date)
        if n:
            keys.append(n)
    keys.append(refs.noref_key(a.id, c.issue_date, c.title))
    for k in keys:
        row = ctx.db.find_ref(k)
        if row and row["has_text"]:
            return True
    # A scanned PDF never gets text (F-16). Its archived bytes make it complete, so it is not fetched again daily.
    row = ctx.db.one("select 1 as x from records where source = %s and url = %s and (text is not null or "
                     "(pdf_sha256 is not null and meta->>'no_text_layer' = 'true'))", (a.id, c.url))
    return row is not None


def fetch_detail(ctx: Ctx, a: Adapter, c: Candidate) -> tuple[Detail | None, str | None, str | None]:
    """Fetch the item page or PDF. Returns (detail, pdf_sha256, storage_key)."""
    url = a.detail_url(c)
    if not url:
        return None, None, None
    res = ctx.http.get(url, source=a.id, expect=a.detail_expect(c), conditional=False, headers=a.detail_headers(c))
    d = a.parse_detail(res.content, c, res.headers.get("content-type"))
    sha = key = None
    if res.content[:4] == b"%PDF":
        sha, key = res.sha256, res.headers.get("x-storage-key")
    if d.pdf_url and d.pdf_url != url:
        pdf = ctx.http.get(d.pdf_url, source=a.id, expect="pdf", conditional=False, headers=a.detail_headers(c))
        pd = a.parse_detail(pdf.content, c, pdf.headers.get("content-type"))
        sha, key = pdf.sha256, pdf.headers.get("x-storage-key")
        d = Detail(text=pd.text, pages=pd.pages, pdf_url=d.pdf_url, ref_raw=d.ref_raw or pd.ref_raw,
                   effective_date=d.effective_date or pd.effective_date,
                   comment_deadline=d.comment_deadline or pd.comment_deadline, meta={**pd.meta, **d.meta})
    return d, sha, key


def run_register(ctx: Ctx, a: Adapter, since: date | None = None, backfill: bool = False,
                 chunks: Iterable[tuple[str, str, dict]] | None = None) -> SourceResult:
    r = SourceResult(a.id)
    details = 0
    for chunk, url, kw in (chunks if chunks is not None else a.listing_urls(since, backfill)):
        if backfill and ctx.db is not None and ctx.db.chunk_done(a.id, chunk):
            continue
        chunk_new = 0
        try:
            content = _listing(ctx, a, chunk, url, kw, conditional=not backfill and not kw)
            if content is None:
                continue
            cands = [c for c in a.parse_listing(content, url) if a.keep(c)]
            if len(cands) < a.health.min_items and not backfill:
                raise FetchError(url, "parse", f"listing parsed to {len(cands)} rows (min {a.health.min_items})")
            r.listed += len(cands)
            for c in cands:
                if since and c.issue_date and c.issue_date < since and not backfill:
                    r.skipped += 1
                    continue
                if _known(ctx, a, c):
                    r.skipped += 1
                    continue
                if details >= ctx.max_details:
                    r.skipped += 1
                    continue
                if ctx.out_of_time():
                    r.skipped += 1
                    r.out_of_time = True
                    continue
                details += 1
                try:
                    d, sha, key = fetch_detail(ctx, a, c)
                except (FetchError, RobotsDisallowed) as e:
                    r.errors.append(f"detail {c.url}: {e}")
                    d, sha, key = None, None, None
                rec = a.build(c, d, sha, key)
                if ctx.db is None:
                    r.new += 1
                    continue
                _, is_new = ctx.db.upsert_record(rec)
                r.new += is_new
                r.updated += not is_new
                chunk_new += is_new
            if backfill and ctx.db is not None:
                ctx.db.mark_chunk(a.id, chunk, "done", chunk_new)
        except SharedHostBusy:
            r.deferred = True
            break
        except (FetchError, RobotsDisallowed) as e:
            r.errors.append(str(e))
            if backfill and ctx.db is not None:
                ctx.db.mark_chunk(a.id, chunk, "failed", chunk_new, str(e)[:300])
        except Exception as e:  # noqa: BLE001  one source never stops the run
            r.errors.append(f"{type(e).__name__}: {e}")
            log.error("adapter_crash", source=a.id, tb=traceback.format_exc()[-2000:])
    _health(ctx, a, r)
    return r


def run_snapshot(ctx: Ctx, a: Adapter) -> SourceResult:
    from .textx import html_text, pdf_text
    r = SourceResult(a.id)
    for t in a.snapshot_targets():
        try:
            res = ctx.http.get(t.url, source=a.id, expect=t.expect, conditional=False)
            x = pdf_text(res.content) if res.content[:4] == b"%PDF" else html_text(res.content, t.selector)
            if t.must_contain and "".join(t.must_contain.split()).lower() not in "".join(x.text.split()).lower():
                raise FetchError(t.url, "wrong_page", f"{t.must_contain} is not on the page", 200)
            r.listed += 1
            upd = a.updated_as_on(x.text)
            prev = ctx.db.last_snapshot(t.url) if ctx.db is not None else None
            # Hash the extracted text, not the bytes: page chrome (dates, visitor counters) must not count as change.
            from .storage import sha256
            h = sha256(x.text.encode("utf-8"))
            changed = prev is not None and prev["sha256"] != h
            diff = None
            if changed:
                diff = "\n".join(difflib.unified_diff(prev["text"].splitlines(), x.text.splitlines(), "before",
                                                      "after", lineterm="", n=1))[:20000]
                r.snapshots_changed += 1
            if ctx.db is not None and (prev is None or changed):
                ctx.db.insert_snapshot(source=a.id, url=t.url, sha256=h, updated_as_on=upd,
                                       prev_sha256=prev["sha256"] if prev else None, changed=changed, diff=diff,
                                       text=x.text, storage_key=res.headers.get("x-storage-key"))
            c = Candidate(url=t.url, title=t.title, issue_date=None, ref_raw=t.ref_raw)
            d = Detail(text=x.text, pages=x.pages, meta={"updated_as_on": upd.isoformat() if upd else None})
            rec = a.build(c, d, res.sha256 if res.content[:4] == b"%PDF" else None,
                          res.headers.get("x-storage-key") if res.content[:4] == b"%PDF" else None)
            if ctx.db is not None:
                _, is_new = ctx.db.upsert_record(rec)
                r.new += is_new
                r.updated += not is_new
        except SharedHostBusy:
            r.deferred = True
            break
        except (FetchError, RobotsDisallowed) as e:
            r.errors.append(str(e))
        except Exception as e:  # noqa: BLE001
            r.errors.append(f"{type(e).__name__}: {e}")
            log.error("snapshot_crash", source=a.id, tb=traceback.format_exc()[-2000:])
    _health(ctx, a, r)
    return r


def _health(ctx: Ctx, a: Adapter, r: SourceResult) -> None:
    if ctx.db is None or r.deferred:
        return
    if r.errors and r.listed == 0:
        ctx.db.health_error(a.id, r.errors[0])
    else:
        ctx.db.health_ok(a.id, r.listed, r.new)


def run(ctx: Ctx, a: Adapter, since: date | None = None, backfill: bool = False) -> SourceResult:
    return run_snapshot(ctx, a) if a.kind == "snapshot" else run_register(ctx, a, since, backfill)
