"""B6: load the source map's section F seed records first, then check them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

import yaml

from . import refs
from .adapters.base import Candidate
from .adapters.sebi import AJAX, BASE, SebiLegal
from .http import RobotsDisallowed, SharedHostBusy
from .ingest import Ctx, fetch_detail
from .registry import all_adapters
from .settings import CONFIG
from .vendor.events_bot.fetch import FetchError


class SebiPressSearch(SebiLegal):
    id = "sebi_press_search"
    tier = 1
    doc_type = "press_release"
    sid, ssid, smid = 6, 23, 0
    section_text, subsection_text = "Media & Notifications", "Press Releases"


def load_seeds() -> list[dict]:
    return yaml.safe_load((CONFIG / "seeds.yaml").read_text(encoding="utf-8"))["seeds"]


@dataclass
class SeedResult:
    id: str
    name: str
    status: str          # loaded | missing_url | not_found | error
    ref_norm: str | None = None
    detail: str = ""


def _adapter(aid: str | None):
    if aid == "sebi_press_search":
        return SebiPressSearch()
    return all_adapters().get(aid) if aid else None


def _find(ctx: Ctx, a, s: dict) -> Candidate | None:
    f = s["find"]
    if "search" in f:   # SEBI listing search with a date range
        form = {"nextValue": "1", "next": "s", "search": f["search"], "fromDate": date.fromisoformat(str(f["from"])).strftime("%d-%m-%Y"),
                "toDate": date.fromisoformat(str(f["to"])).strftime("%d-%m-%Y"), "fromYear": "", "toYear": "",
                "deptId": "", "sid": str(a.sid), "ssid": str(a.ssid), "smid": str(a.smid), "ssidhidden": str(a.ssid),
                "intmid": "-1", "sText": a.section_text, "ssText": a.subsection_text, "smText": "", "doDirect": "-1"}
        res = ctx.http.fetch(AJAX, source=a.id, expect="html", form=form,
                             headers={"Referer": BASE.format(sid=a.sid, ssid=a.ssid, smid=a.smid)})
        cands = a.parse_listing(res.content, AJAX)
        return cands[0] if cands else None
    rx = re.compile(re.escape(f["title"]), re.I)
    if "chunk_year" in f:
        chunks = [c for c in a.listing_urls(date(int(f["chunk_year"]), 1, 1), True) if c[0] == str(f["chunk_year"])]
    else:
        chunks = list(a.listing_urls(None, False))
    for _, url, kw in chunks:
        res = ctx.http.fetch(url, source=a.id, expect=a.listing_expect, conditional=False, **kw)
        for c in a.parse_listing(res.content, url):
            if rx.search(c.title):
                return c
    return None


def load(ctx: Ctx) -> list[SeedResult]:
    out = []
    for s in load_seeds():
        r = SeedResult(s["id"], s["name"], "error")
        try:
            if (s.get("adapter") or "").startswith("eb_"):
                row = ctx.db.one("select ref_norm from records where source = %s and title ilike %s limit 1",
                                 (s["adapter"], f"%{s['find']['title']}%")) if ctx.db else None
                r.status, r.ref_norm = ("loaded", row["ref_norm"]) if row else ("not_found", None)
                r.detail = "" if row else "read through events_bot_share once the views are applied (F-07)"
                out.append(r)
                continue
            a = _adapter(s.get("adapter"))
            if a is None or (not s.get("url") and not s.get("find")):
                r.status, r.detail = "missing_url", "no official URL identified yet"
                out.append(r)
                continue
            if a.kind == "snapshot":
                from .ingest import run_snapshot
                res = run_snapshot(ctx, a)
                r.status = "loaded" if not res.errors else "error"
                r.ref_norm = s.get("expected_ref")
                r.detail = "; ".join(res.errors)[:300]
                out.append(r)
                continue
            if s.get("url"):
                d0 = date.fromisoformat(str(s["issue_date"])) if s.get("issue_date") else None
                c = Candidate(url=s.get("page_url") or s["url"], title=s["name"], issue_date=d0,
                              pdf_url=s["url"] if s["url"].lower().endswith(".pdf") else None)
            else:
                c = _find(ctx, a, s)
                if c is None:
                    r.status, r.detail = "not_found", "not in the listing searched"
                    out.append(r)
                    continue
            d, sha, key = fetch_detail(ctx, a, c)
            rec = a.build(c, d, sha, key)
            rec.meta["seed"] = s["id"]
            if s.get("expected_ref") and d and d.text and rec.ref_norm != s["expected_ref"]:
                # The printed reference wins over a weaker key, but only if the text carries it verbatim.
                found = [f.norm for f in refs.find_refs(d.text, issuer=a.issuer, when=c.issue_date)]
                if s["expected_ref"] in found:
                    rec.aliases = sorted({*rec.aliases, rec.ref_norm} - {s["expected_ref"]})
                    rec.ref_norm = s["expected_ref"]
            if ctx.db is not None:
                ctx.db.upsert_record(rec)
            r.status, r.ref_norm = "loaded", rec.ref_norm
        except (FetchError, RobotsDisallowed, SharedHostBusy) as e:
            r.detail = f"{type(e).__name__}: {str(e)[:300]}"
        out.append(r)
    return out


def check(db) -> list[dict]:
    """Seeds checked: present, expected ref matches, expected phrases found verbatim in the stored text."""
    out = []
    for s in load_seeds():
        row = db.one("select ref_norm, text, pdf_sha256, url from records where meta->>'seed' = %s "
                     "or ref_norm = %s limit 1", (s["id"], s.get("expected_ref") or "-"))
        problems = []
        if row is None:
            problems.append("not loaded")
        else:
            if s.get("expected_ref") and row["ref_norm"] != s["expected_ref"]:
                problems.append(f"ref is {row['ref_norm']}, expected {s['expected_ref']}")
            for p in s.get("expect_in_text", []):
                if not row["text"] or p.lower() not in row["text"].lower():
                    problems.append(f"phrase not in text: {p}")
            if row["text"] is None:
                problems.append("no text")
        out.append({"id": s["id"], "name": s["name"], "ok": not problems, "problems": problems})
    return out
