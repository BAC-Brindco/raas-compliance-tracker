"""B3: read the ten events_bot sources through the read-only views in schema events_bot_share (rule 1).

No second poller. For each events_bot item the tracker has not seen, it fetches that item's own page
or PDF once (one request per new item, never a listing) to get the reference number and the hash.
Where events_bot already archived the item PDF (digested SEBI items), the bytes come from the
document_blobs view and nothing is fetched.

Until the events_bot owners apply docs/proposals/events_bot (FLAGS F-07) the views do not exist and
this step reports "views not applied" and does nothing else.
"""
from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from datetime import date, datetime

import structlog

from . import refs
from .adapters.base import Adapter, Candidate, Detail, HealthRule
from .adapters.rbi import detail_from_page
from .adapters.sebi import pdf_from_detail
from .ingest import Ctx, SourceResult
from .textx import html_text, pdf_text
from .http import RobotsDisallowed, SharedHostBusy
from .vendor.events_bot.fetch import FetchError
from .vendor.events_bot.timeutil import IST

log = structlog.get_logger()


@dataclass(frozen=True)
class Shared:
    source_id: str          # events_bot source id
    issuer: str
    doc_type: str
    tier: int
    keep: re.Pattern | None = None   # title filter (None keeps every item)
    entity_type: tuple[str, ...] = ("ALL",)


_FX = r"FEMA|foreign exchange|LRS|liberalised remittance|overseas|ODI|OPI|crypto|virtual digital|VDA|withdraw|master direction|authorised dealer|A\.P\. \(DIR"
SHARED = {
    "sebi_circ": Shared("sebi_circ", "SEBI", "circular", 1),
    "sebi_pr": Shared("sebi_pr", "SEBI", "press_release", 1),
    "rbi_notif": Shared("rbi_notif", "RBI", "rbi_notification", 1),
    "rbi_pr": Shared("rbi_pr", "RBI", "press_release", 2, re.compile(_FX + r"|alert list|forex", re.I)),
    "rbi_mpc": Shared("rbi_mpc", "RBI", "policy_statement", 1,
                      re.compile(r"Developmental and Regulatory Policies", re.I)),
    "cbdt": Shared("cbdt", "CBDT", "cbdt_notification", 1),
    "pib": Shared("pib", "PIB", "press_release", 2,
                  re.compile(r"Ministry of Finance|FIU|Financial Intelligence|Economic Affairs|SEBI|RBI|"
                             r"money laundering|PMLA|FEMA|crypto|virtual digital|Income.?tax|CBDT", re.I)),
    "prs": Shared("prs", "PRS", "bill", 2,
                  re.compile(r"Securities Markets Code|Finance Bill|crypto|virtual digital|Income.?tax|"
                             r"Foreign Exchange|Money Laundering|Banking|SEBI|Depositor|Insolvency|LLP|"
                             r"Limited Liability|Companies", re.I)),
    "india_budget": Shared("india_budget", "BUDGET", "budget_document", 1),
    "bse_notices": Shared("bse_notices", "BSE", "exchange_notice", 1,
                          re.compile(r"margin|position limit|surveillance|member|trading|compliance|SEBI|"
                                     r"derivative|currency|commodit|client|KYC|collateral|clearing|settlement|"
                                     r"circular|penalt|ASM|GSM", re.I),
                          ("MEMBER", "ALL")),
}


class SharedAdapter(Adapter):
    """Record builder for one shared source. Never lists anything itself."""
    kind = "reuse"
    health = HealthRule(max_consecutive_errors=3)

    def __init__(self, s: Shared):
        self.s = s
        self.id = f"eb_{s.source_id}"
        self.tier = s.tier
        self.issuer = s.issuer
        self.doc_type = s.doc_type
        self.entity_type = s.entity_type

    def own_ref(self, norm: str) -> bool:
        if self.issuer == "SEBI":
            return norm.startswith("SEBI")
        if self.issuer == "RBI":
            return norm.startswith(("RBI/", "RBI AP DIR", "FEMA", "RBI PR"))
        return True

    def alias_ok(self, norm: str) -> bool:
        return self.issuer == "RBI" and norm.startswith(("RBI AP DIR", "RBI/"))


def views_applied(db) -> bool:
    return db.one("select to_regclass('events_bot_share.items') is not null as ok")["ok"]


def _candidate(s: Shared, item: dict) -> Candidate:
    pub = item.get("source_published_at")
    d = pub.astimezone(IST).date() if isinstance(pub, datetime) else None
    meta = item.get("meta") or {}
    ref_raw = None
    if s.source_id == "sebi_pr" and meta.get("number"):
        ref_raw = f"PR No. {meta['number']}"
    if s.source_id == "bse_notices":
        m = re.search(r"(\d{8}-\d+)", item.get("ext_id") or "")
        ref_raw = m.group(1) if m else None
    if s.source_id == "pib":
        m = re.search(r"PRID=(\d+)", item.get("url") or "", re.I)
        ref_raw = f"PRID={m.group(1)}" if m else None
    doc_type = s.doc_type
    if s.source_id == "sebi_circ" and meta.get("feed") == "consultation":
        doc_type = "draft_consultation"
    return Candidate(url=item["url"], title=item["title"], issue_date=d, ref_raw=ref_raw, doc_type=doc_type,
                     meta={"events_bot_status": item.get("status"), "events_bot_ref": item.get("ref")})


def archived_by_url(db, url: str) -> tuple[bytes, str] | None:
    """Bytes events_bot already archived for this exact URL (digested item PDFs), via the views."""
    row = db.one("select d.sha256, b.gz from events_bot_share.documents d "
                 "join events_bot_share.document_blobs b on b.storage_key = d.storage_key "
                 "where d.url = %s order by d.fetched_at desc limit 1", (url,))
    return (gzip.decompress(row["gz"]), row["sha256"]) if row else None


def _pdf(ctx: Ctx, a: "SharedAdapter", url: str) -> tuple[Detail, str | None, str | None]:
    arch = archived_by_url(ctx.db, url) if ctx.db is not None else None
    if arch:
        sha, key = ctx.http.store.put(arch[0])   # same bytes, now also in the tracker's own store
        x = pdf_text(arch[0])
        return Detail(text=x.text, pages=x.pages, pdf_url=url, meta={"bytes_from": "events_bot"}), sha, key
    p = ctx.http.get(url, source=a.id, expect="pdf", conditional=False)
    x = pdf_text(p.content)
    return Detail(text=x.text, pages=x.pages, pdf_url=url), p.sha256, p.headers.get("x-storage-key")


def fetch_shared_detail(ctx: Ctx, a: SharedAdapter, c: Candidate) -> tuple[Detail | None, str | None, str | None]:
    sid = a.s.source_id
    u = c.url
    if u.lower().endswith(".pdf"):
        return _pdf(ctx, a, u)
    meta: dict = {}
    try:
        page = ctx.http.get(u, source=a.id, expect="html", conditional=False).content
    except (FetchError, RobotsDisallowed, SharedHostBusy):
        # Direct fetch failed (F-21): use the page bytes events_bot archived, if it kept them. Direct comes
        # first because it is the fuller and fresher copy, the archive is the fallback.
        arch = archived_by_url(ctx.db, u) if ctx.db is not None else None
        if not arch:
            raise
        page = arch[0]
        ctx.http.store.put(page)
        meta = {"bytes_from": "events_bot"}
    if sid in ("sebi_circ", "sebi_pr"):
        pdf = pdf_from_detail(page, u)
    elif sid in ("rbi_notif", "rbi_pr"):
        pdf = detail_from_page(page, u).pdf_url
    else:
        pdf = None
    if pdf:
        try:
            return _pdf(ctx, a, pdf)
        except (FetchError, RobotsDisallowed, SharedHostBusy):
            pass       # keep the page text rather than lose the item
    x = html_text(page)
    return Detail(text=x.text, pages=1, meta=meta), None, None


def run_reuse(ctx: Ctx, sources: list[str] | None = None, since: date | None = None,
              limit_per_source: int = 200) -> list[SourceResult]:
    if ctx.db is None:
        return []
    if not views_applied(ctx.db):
        r = SourceResult("events_bot_share")
        r.errors.append("views not applied (FLAGS F-07): REUSE sources are idle until events_bot owners approve")
        return [r]
    out = []
    for sid, s in SHARED.items():
        if sources and sid not in sources:
            continue
        a = SharedAdapter(s)
        r = SourceResult(a.id)
        wm = ctx.db.one("select coalesce(max(events_bot_item_id), 0) as m from records where source = %s", (a.id,))["m"]
        items = ctx.db.q("select id, ref, source_id, ext_id, url, title, source_published_at, status, dup_of, meta "
                         "from events_bot_share.items where source_id = %s and id > %s and dup_of is null "
                         "and (%s::date is null or source_published_at >= %s::date) order by id limit %s",
                         (sid, wm, since, since, limit_per_source))
        r.listed = len(items)
        for it in items:
            c = _candidate(s, it)
            if s.keep is not None and not s.keep.search(c.title):
                r.skipped += 1
                continue
            try:
                d, sha, key = fetch_shared_detail(ctx, a, c)
            except SharedHostBusy:
                r.deferred = True       # nothing archived either: try again next run, watermark not moved
                break
            except (FetchError, RobotsDisallowed) as e:
                r.errors.append(f"{c.url}: {e}")
                d, sha, key = None, None, None
            rec = a.build(c, d, sha, key)
            rec.events_bot_item_id = it["id"]
            _, is_new = ctx.db.upsert_record(rec)
            r.new += is_new
            r.updated += not is_new
        if r.errors and r.new == 0 and r.listed:
            ctx.db.health_error(a.id, r.errors[0])
        else:
            ctx.db.health_ok(a.id, r.listed, r.new)
        out.append(r)
    return out


def upstream_health(db) -> list[dict]:
    """events_bot's own health rows for the shared sources (stale-source alerts in the tracker)."""
    if not views_applied(db):
        return []
    return db.q("select source_id, last_success_at, last_new_item_at, consecutive_errors, last_error "
                "from events_bot_share.source_health")


def normalised_events_bot_ref(item: dict, s: Shared) -> str | None:
    c = _candidate(s, item)
    return refs.normalise(c.ref_raw, issuer=s.issuer, when=c.issue_date) if c.ref_raw else None
