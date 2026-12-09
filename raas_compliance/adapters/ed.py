"""Enforcement Directorate press releases (ed_press), Tier 3, keyword-filtered at ingest.

The press-release page (enforcementdirectorate.gov.in/media/press-release/) is an empty table filled by
script from a public JSON endpoint, which the plain client reads directly:

    GET /umbraco/backoffice/api/PressReleaseApi/GetPublic?language=en
    -> [{"Id": 4741, "Description": "...", "ReleaseDate": "2026-11-30T00:00:00",
         "PdfUrl": "/media/press-release-documents/<uuid>_<file>.pdf", "CreatedDate": "...", "Language": "en"}]

The answer holds the whole archive (2,222 English items from 1 Jun 2022 on 9 Dec 2026, about 1.5 MB);
the page only shows the last six months. So one request serves both the daily run and the backfill.
Press releases carry no number: the record keys on (source, date, title) through refs.noref_key.
"""
from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import quote

from .base import Adapter, Candidate, HealthRule, parse_date

ED = "https://enforcementdirectorate.gov.in"
ED_API = ED + "/umbraco/backoffice/api/PressReleaseApi/GetPublic?language=en"
ED_PAGE = ED + "/media/press-release/"
BACKFILL_FROM = date(2022, 8, 22)


def parse_ed_json(content: bytes, base: str = ED) -> list[Candidate]:
    d = json.loads(content.decode("utf-8-sig", "replace"))
    if not isinstance(d, list):
        raise ValueError("ED press-release API did not answer a list (layout drift)")
    out = []
    for x in d:
        desc = re.sub(r"\s+", " ", (x.get("Description") or "")).strip()
        pdf = (x.get("PdfUrl") or "").strip()
        if not desc or (x.get("Language") or "en") != "en":
            continue
        url = (base + quote(pdf, safe="/:%-_.~")) if pdf.startswith("/") else (pdf or ED_PAGE)
        when = parse_date((x.get("ReleaseDate") or "")[:10])
        out.append(Candidate(url=url, title=desc, issue_date=when, pdf_url=url if pdf else None,
                             meta={"ed_id": x.get("Id")}))
    out.sort(key=lambda c: (c.issue_date or date.min, c.meta.get("ed_id") or 0), reverse=True)
    return out


class EdPress(Adapter):
    id = "ed_press"
    tier = 3
    issuer = "ED"
    doc_type = "press_release"
    hosts = ("enforcementdirectorate.gov.in",)
    entity_type = ("ALL",)
    listing_expect = "json"
    phase = "D"
    # The API returns the full archive; after keep() it still yields well over 100 items, and ED issues
    # FEMA or crypto/hawala releases every week or two.
    health = HealthRule(max_consecutive_errors=3, stale_after_days=30, min_items=20)
    FEMA = re.compile(r"\b(FEMA|Foreign\s+Exchange\s+Management)\b", re.I)
    THEMES = re.compile(r"\b(crypto\w*|virtual\s+digital\s+assets?|VDAs?|bitcoins?|stable\s?coins?|USDT|"
                        r"remittances?|hawala|forex|foreign\s+exchange|LRS|liberali[sz]ed\s+remittance|"
                        r"overseas|offshore|cross[\s-]+border)\b", re.I)
    since_floor = BACKFILL_FROM

    def listing_urls(self, since, backfill):
        yield "all", ED_API, {"headers": {"Referer": ED_PAGE, "Accept": "application/json"}}

    def parse_listing(self, content, url):
        return parse_ed_json(content)

    def keep(self, c):
        """Every FEMA release; PMLA (or unlabelled ED) releases only on the crypto/remittance/hawala/forex/
        LRS/overseas themes."""
        if c.issue_date and c.issue_date < self.since_floor:
            return False
        t = c.title
        return bool(self.FEMA.search(t) or self.THEMES.search(t))

    def detail_expect(self, c):
        return "pdf"

    def own_ref(self, norm):
        return False      # press releases have no number of their own; cited numbers are not this item

    def ref_for(self, c, d=None):
        from .. import refs
        return refs.noref_key(self.id, c.issue_date, c.title), None, []


ADAPTERS = [EdPress]
