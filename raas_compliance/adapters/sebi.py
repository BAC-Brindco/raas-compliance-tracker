"""SEBI legal sub-sections the events_bot does not poll (OVERLAP_AUDIT A2, A3, A6, A7).

Listing pages (server-rendered, 25 rows, newest first):
    HomeAction.do?doListing=yes&sid=1&ssid=<ssid>&smid=0
Backfill uses the listing's own AJAX search with a date range, so history is read the way a person
would page through it, one 3-month window at a time:
    POST sebiweb/ajax/home/getnewslistinfo.jsp  (fromDate/toDate dd-mm-yyyy, doDirect = page index)
Detail pages embed the PDF in an iframe: src='../../../web/?file=<pdf url>'.
Reference numbers are printed on the PDF's first page, either SEBI/HO/.../P/CIR/YYYY/NNN or the
e-office form HO/17/11/12(2)2026-DDHS-POD1/I/22420/2026, and SEBI/LAD-NRO/GN/YYYY/NNN for gazette text.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import unquote, urlparse

from selectolax.parser import HTMLParser

from .base import Adapter, Candidate, Detail, HealthRule, absolute, parse_date

BASE = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid={sid}&ssid={ssid}&smid={smid}"
AJAX = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
_ID = re.compile(r"_(\d+)\.html?$")
_AMENDED = re.compile(r"Last\s+amended\s+on\s+([A-Z][a-z]+\.?\s+\d{1,2},?\s+\d{4})", re.I)
BACKFILL_FROM = date(2022, 8, 22)   # FLAGS F-01


def parse_listing_html(content: bytes, base_url: str) -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    table = tree.css_first("table#sample_1") or tree.css_first("table")
    out: list[Candidate] = []
    for tr in (table.css("tr") if table else []):
        tds = tr.css("td")
        a = tr.css_first("a")
        if len(tds) < 2 or a is None:
            continue
        href = a.attributes.get("href") or ""
        m = _ID.search(href)
        if not m:
            continue
        title = re.sub(r"\s+", " ", (a.attributes.get("title") or a.text(strip=True))).strip()
        first = tds[0].text(strip=True)
        d = parse_date(first)
        meta = {"sebi_id": int(m.group(1))}
        if d is None and re.fullmatch(r"\d{4}", first):
            meta["issued_year"] = int(first)
            am = _AMENDED.search(title)
            d = parse_date(am.group(1)) if am else None
        pdf = None
        for extra in tr.css("a")[1:]:
            h = extra.attributes.get("href") or ""
            if h.lower().endswith(".pdf"):
                pdf = absolute(base_url, h)
        out.append(Candidate(url=absolute(base_url, href), title=title, issue_date=d, pdf_url=pdf, meta=meta))
    return out


def pdf_from_detail(content: bytes, base_url: str) -> str | None:
    s = content.decode("utf-8", "replace")
    m = re.search(r"""(?:src|href)=['"][^'"]*?\?file=([^'"]+\.pdf)['"]""", s, re.I)
    if m:
        return absolute(base_url, unquote(m.group(1)))
    m = re.search(r"""(?:src|href)=['"]([^'"]+/sebi_data/[^'"]+\.pdf)['"]""", s, re.I)
    return absolute(base_url, m.group(1)) if m else None


class SebiLegal(Adapter):
    issuer = "SEBI"
    hosts = ("www.sebi.gov.in",)
    sid, ssid, smid = 1, 0, 0
    section_text, subsection_text = "Legal", ""

    def listing_urls(self, since, backfill):
        url = BASE.format(sid=self.sid, ssid=self.ssid, smid=self.smid)
        if not backfill:
            yield "latest", url, {}
            return
        start = since or BACKFILL_FROM
        end = date.today()
        while start <= end:
            stop = min(end, start + timedelta(days=91))
            for page in range(0, 8):   # 8 x 25 rows per quarter is far above any quarter's volume
                form = {"nextValue": "1", "next": "s" if page == 0 else "n", "search": "",
                        "fromDate": start.strftime("%d-%m-%Y"), "toDate": stop.strftime("%d-%m-%Y"),
                        "fromYear": "", "toYear": "", "deptId": "", "sid": str(self.sid), "ssid": str(self.ssid),
                        "smid": str(self.smid), "ssidhidden": str(self.ssid), "intmid": "-1",
                        "sText": self.section_text, "ssText": self.subsection_text, "smText": "",
                        "doDirect": "-1" if page == 0 else str(page)}
                yield f"{start.isoformat()}:{page}", AJAX, {"form": form, "headers": {"Referer": url}}
            start = stop + timedelta(days=1)

    def parse_listing(self, content, url):
        return parse_listing_html(content, "https://www.sebi.gov.in/")

    def detail_url(self, c):
        return c.url

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        if content[:4] == b"%PDF":
            return super().parse_detail(content, c, content_type)
        pdf = pdf_from_detail(content, c.url) or c.pdf_url
        if pdf:
            return Detail(pdf_url=pdf)
        d = super().parse_detail(content, c, content_type)   # some items are HTML-only
        return d

    def own_ref(self, norm):
        return norm.startswith("SEBI")


class SebiMasterCirculars(SebiLegal):
    id = "sebi_master_circ"
    tier = 1
    doc_type = "master_circular"
    ssid = 6
    subsection_text = "Master Circulars"
    health = HealthRule(stale_after_days=120, min_items=10)


class SebiRegulations(SebiLegal):
    """Consolidated regulations. The title carries 'Last amended on <date>', the date used here."""
    id = "sebi_regulations"
    tier = 1
    doc_type = "regulation"
    ssid = 3
    subsection_text = "Regulations"
    entity_type = ("ALL", "MEMBER")
    health = HealthRule(stale_after_days=180, min_items=10)

    def listing_urls(self, since, backfill):
        # The listing holds every regulation in force (about 45 rows). Paging is not needed.
        yield "all", BASE.format(sid=self.sid, ssid=self.ssid, smid=self.smid), {}


class SebiGazette(SebiLegal):
    id = "sebi_gazette"
    tier = 1
    doc_type = "gazette_notification"
    ssid = 82
    subsection_text = "Gazette Notification"
    entity_type = ("ALL", "MEMBER")
    health = HealthRule(stale_after_days=365, min_items=5)


class SebiCircularsBackfill(SebiLegal):
    """History of A1 (circulars) before events_bot started on 7 Oct 2026. Backfill only: daily
    polling of this listing is events_bot's (REUSE), so `listing_urls` yields nothing outside backfill."""
    id = "sebi_circ_backfill"
    tier = 1
    doc_type = "circular"
    ssid = 7
    subsection_text = "Circulars"

    def listing_urls(self, since, backfill):
        if backfill:
            yield from super().listing_urls(since, backfill)


class SebiInformalGuidance(SebiLegal):
    """A6: Informal Guidance is under Enforcement (sid 2, ssid 10, no smid split), checked against js/menu.js
    on 9 Dec 2026. SEBI FAQs have no listing sub-section in the Legal or Enforcement menus (FLAGS F-18)."""
    id = "sebi_guidance"
    tier = 2
    doc_type = "guidance"
    sid, ssid, smid = 2, 10, 0
    section_text, subsection_text = "Enforcement", "Informal Guidance"
    health = HealthRule(stale_after_days=365, min_items=3)


class SebiEnforcementOrders(SebiLegal):
    """A7, Tier 3: orders filtered at ingest to the themes the source map names. Orders are split by smid:
    6 is adjudicating officer orders, 2 is whole time member orders (both needed). Other smids are listed
    in docs/OVERLAP_AUDIT.md."""
    id = "sebi_orders"
    tier = 3
    doc_type = "enforcement_order"
    sid, ssid, smid = 2, 9, 6
    section_text, subsection_text = "Enforcement", "Orders"
    phase = "D"
    KEYWORDS = re.compile(r"(AIF|alternative investment fund|PMS|portfolio manager|FPI|foreign portfolio|"
                          r"family office|front.?running|insider trading|PIT Regulations)", re.I)
    health = HealthRule(stale_after_days=30, min_items=5)

    def keep(self, c):
        return bool(self.KEYWORDS.search(c.title))


class SebiWtmOrders(SebiEnforcementOrders):
    id = "sebi_orders_wtm"
    smid = 2
    health = HealthRule(stale_after_days=45, min_items=3)


ADAPTERS = [SebiMasterCirculars, SebiRegulations, SebiGazette, SebiCircularsBackfill, SebiInformalGuidance,
            SebiEnforcementOrders, SebiWtmOrders]


def sebi_id_of(url: str) -> int | None:
    m = _ID.search(urlparse(url).path)
    return int(m.group(1)) if m else None

