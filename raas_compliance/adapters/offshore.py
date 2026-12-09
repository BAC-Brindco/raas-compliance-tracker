"""Offshore book sources (phase D): Federal Register (31 CFR 850 / OIS), OFAC, SEC, IRS and FATF.

Probed 9 Dec 2026 through the tracker's polite client. What each adapter reads, and why:

- fedreg_oisp   www.federalregister.gov public JSON API. Two queries: documents affecting 31 CFR Part 850
                and documents from the Office of Investment Security (agency slug investment-security-office),
                newest first. Comment deadlines come from `comments_close_on`. Backfill: one chunk per year
                from 22 Aug 2022 (the API takes publication_date gte/lte).
- ofac_actions  ofac.treasury.gov/recent-actions (Drupal list, 10 rows per ?page=N). OFAC publishes no
                Recent Actions RSS feed any more. Backfill: page chunks back to 22 Aug 2022 (estimated).
- ofac_sdn      snapshot of the official SDN.XML from the Sanctions List Service (30 MB, redirects to a
                signed S3 URL). The XML carries <Publish_Date> (MM/DD/YYYY), which the CSV does not.
- sec_rules     proposed and final SEC rules via the Federal Register API (agency
                securities-and-exchange-commission): www.sec.gov's own rules RSS (rss/rules/proposed.xml) has
                been frozen since July 2023 and final.xml is 404, and the SEC RSS page itself points at the
                Federal Register. Release numbers come from the API's docket_ids. Press releases come from
                www.sec.gov/news/pressreleases.rss with a declared User-Agent (env SEC_USER_AGENT, generic
                default without contact details, accepted on 9 Dec 2026). Enforcement press releases are dropped.
- irs_guidance  IRS publishes no RSS feeds any more (irs.gov/downloads/rss is an empty directory). Two pages:
                the newsroom "news releases for current month" and the weekly Internal Revenue Bulletin,
                whose HIGHLIGHTS part has one synopsis per Notice / Rev. Proc. / Rev. Rul. / Announcement /
                T.D. / REG, so keep() can filter on topic before any PDF is fetched. www.irs.gov answers 403
                to plain clients (Akamai) and needs curl_cffi impersonation. Backfill: one IRB per week from
                IRB 2022-34 (22 Aug 2022).
- fatf_pubs     www.fatf-gafi.org sits behind a Cloudflare JS challenge (403 "Just a moment..." even for
                robots.txt and with curl_cffi impersonation), so it is unreachable without a browser, which
                rule 5 forbids here. FinCEN's news releases relay every plenary outcome ("Financial Action Task
                Force Identifies Jurisdictions with ... Deficiencies": grey and black list changes), so this
                adapter reads www.fincen.gov/news/news-releases and keeps FATF items. Latest page only: the
                page's date filter and pager are applied client side (same bytes for any query string).
FINRA is dropped until mailbox access is approved.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from selectolax.parser import HTMLParser

from .. import refs
from .base import Adapter, Candidate, Detail, HealthRule, SnapshotTarget, absolute, parse_date

SINCE_FLOOR = date(2022, 8, 22)


def _iso(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ---- Federal Register ------------------------------------------------------------------------------
FR_API = "https://www.federalregister.gov/api/v1/documents.json"
FR_FIELDS = ("document_number", "title", "type", "publication_date", "comments_close_on", "effective_on",
             "html_url", "pdf_url", "body_html_url", "agencies", "abstract", "citation", "action", "docket_ids",
             "regulation_id_numbers")
FR_DOC_TYPE = {"Rule": "final_rule", "Proposed Rule": "draft_rule", "Notice": "notice",
               "Presidential Document": "presidential_document"}


def fr_query(conditions: list[tuple[str, str]], per_page: int = 20, gte: date | None = None,
             lte: date | None = None) -> str:
    q = list(conditions)
    if gte:
        q.append(("conditions[publication_date][gte]", gte.isoformat()))
    if lte:
        q.append(("conditions[publication_date][lte]", lte.isoformat()))
    q += [("order", "newest"), ("per_page", str(per_page))] + [("fields[]", f) for f in FR_FIELDS]
    return FR_API + "?" + urlencode(q, safe="[]")


def parse_fr(content: bytes) -> list[Candidate]:
    d = json.loads(content)
    if "results" not in d and "count" not in d:
        raise ValueError("not a Federal Register documents response")
    out = []
    for r in d.get("results") or []:
        num = r.get("document_number") or ""
        typ = r.get("type") or ""
        out.append(Candidate(
            url=r.get("html_url") or "", title=_ws(r.get("title") or ""), issue_date=_iso(r.get("publication_date")),
            ref_raw=f"FR Doc. {num}" if num else None, pdf_url=r.get("pdf_url"),
            department=", ".join(a.get("name") or a.get("raw_name") or "" for a in r.get("agencies") or []) or None,
            doc_type=FR_DOC_TYPE.get(typ, "notice"),
            meta={"fr_doc": num, "fr_type": typ, "citation": r.get("citation"), "action": r.get("action"),
                  "comments_close_on": r.get("comments_close_on"), "effective_on": r.get("effective_on"),
                  "body_html_url": r.get("body_html_url"), "docket_ids": r.get("docket_ids") or [],
                  "rin": r.get("regulation_id_numbers") or [], "abstract": r.get("abstract")}))
    return out


class FederalRegisterAdapter(Adapter):
    """Shared Federal Register API plumbing. Subclasses set QUERIES [(chunk, conditions)]."""
    listing_expect = "json"
    QUERIES: list[tuple[str, list[tuple[str, str]]]] = []
    BACKFILL_QUERY: list[tuple[str, str]] = []

    def listing_urls(self, since, backfill):
        if not backfill:
            for name, cond in self.QUERIES:
                yield name, fr_query(cond, per_page=20), {}
            return
        start = max(since or SINCE_FLOOR, SINCE_FLOOR)
        for y in range(start.year, date.today().year + 1):
            gte = max(start, date(y, 1, 1))
            yield f"{y}", fr_query(self.BACKFILL_QUERY, per_page=1000, gte=gte, lte=date(y, 12, 31)), {}

    def parse_listing(self, content, url):
        return parse_fr(content)

    def detail_url(self, c):
        if c.meta.get("body_html_url"):
            return c.meta["body_html_url"]
        # html_url is the full reader page; the bare full text lives at a derivable path
        m = re.search(r"/documents/(\d{4}/\d{2}/\d{2})/([\w-]+)/", c.url or "")
        return f"https://www.federalregister.gov/documents/full_text/html/{m.group(1)}/{m.group(2)}.html" if m else c.url

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        d = super().parse_detail(content, c, content_type)
        d.comment_deadline = _iso(c.meta.get("comments_close_on"))
        d.effective_date = _iso(c.meta.get("effective_on"))
        return d

    def build(self, c, d, pdf_sha, storage_key):
        # The deadline is in the listing: keep it even when the detail fetch failed.
        rec = super().build(c, d, pdf_sha, storage_key)
        rec.comment_deadline = rec.comment_deadline or _iso(c.meta.get("comments_close_on"))
        rec.effective_date = rec.effective_date or _iso(c.meta.get("effective_on"))
        return rec

    def fr_ref(self, c):
        num = c.meta.get("fr_doc") or ""
        if num.upper().startswith("C1-") or num.upper().startswith("C2-"):
            # corrections carry their own number ("C1-2024-25773"); refs.fr_doc does not match the prefix
            return f"FR {num.upper()}"
        return refs.normalise(f"FR Doc. {num}") if num else None


class FedRegOisp(FederalRegisterAdapter):
    """31 CFR Part 850 (Outbound Investment Security Program) and Treasury's Office of Investment Security."""
    id = "fedreg_oisp"
    tier = 3
    issuer = "TREASURY"
    doc_type = "fr_document"
    hosts = ("www.federalregister.gov",)
    entity_type = ("OFFSHORE",)
    phase = "D"
    # OIS publishes a handful of documents a year (one in 2025), so the stale window is long.
    health = HealthRule(stale_after_days=400, min_items=1)
    QUERIES = [("cfr850", [("conditions[cfr][title]", "31"), ("conditions[cfr][part]", "850")]),
               ("ois", [("conditions[agencies][]", "investment-security-office")])]
    BACKFILL_QUERY = [("conditions[agencies][]", "investment-security-office")]

    def ref_for(self, c, d=None):
        n = self.fr_ref(c)
        return (n, c.ref_raw, []) if n else super().ref_for(c, d)


# ---- OFAC ------------------------------------------------------------------------------------------
OFAC = "https://ofac.treasury.gov"
OFAC_RA = OFAC + "/recent-actions"


def parse_ofac_actions(content: bytes, base_url: str = OFAC) -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    rows = tree.css("div.view-recent-actions-search div.views-row") or tree.css("div.search-result.views-row")
    out = []
    for row in rows:
        a = next((x for x in row.css("a") if re.match(r"^/recent-actions/\d{8}", x.attributes.get("href") or "")), None)
        if a is None:
            continue
        href = a.attributes.get("href") or ""
        slug = href.rstrip("/").rsplit("/", 1)[-1]
        text = _ws(row.text(separator=" "))
        m = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})\s*-", text)
        cats = [_ws(x.text()) for x in row.css("a") if x is not a]
        out.append(Candidate(url=absolute(base_url, href), title=_ws(a.text()),
                             issue_date=parse_date(m.group(1)) if m else None,
                             meta={"ofac_slug": slug, "categories": cats}))
    if not out and b"view-recent-actions-search" not in content:
        raise ValueError("OFAC recent actions list not found (layout drift or block page)")
    return out


def ofac_ra_key(slug: str, issue_date: date | None) -> str | None:
    """'20261208' -> 'OFAC RA 2026-12-08'; '20250115_33' -> 'OFAC RA 2026-01-15-33' (several actions a day)."""
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:[_-](\w+))?", slug or "")
    if not m:
        return f"OFAC RA {issue_date.isoformat()}" if issue_date else None
    base = f"OFAC RA {m.group(1)}-{m.group(2)}-{m.group(3)}"
    return f"{base}-{m.group(4)}" if m.group(4) else base


class OfacActions(Adapter):
    id = "ofac_actions"
    tier = 1
    issuer = "OFAC"
    doc_type = "ofac_recent_action"
    hosts = ("ofac.treasury.gov",)
    entity_type = ("OFFSHORE",)
    phase = "D"
    health = HealthRule(stale_after_days=21, min_items=5)
    PER_YEAR = 160          # observed ~10 actions per 3-4 weeks in late 2026; pages are 10 rows

    def listing_urls(self, since, backfill):
        yield "p0", OFAC_RA, {}
        if not backfill:
            return
        start = max(since or SINCE_FLOOR, SINCE_FLOOR)
        pages = math.ceil((date.today() - start).days / 365 * self.PER_YEAR / 10) + 5
        for p in range(1, pages + 1):
            yield f"p{p}", f"{OFAC_RA}?page={p}", {}

    def parse_listing(self, content, url):
        return parse_ofac_actions(content)

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        from ..textx import html_text
        x = html_text(content, "#block-ofac-content")
        m = re.search(r"Release Date\s+(\d{2}/\d{2}/\d{4})", x.text)
        meta = {}
        if m:
            mm, dd, yy = m.group(1).split("/")
            meta["release_date"] = date(int(yy), int(mm), int(dd)).isoformat()
        pr = re.search(rb'href="(https://home\.treasury\.gov/news/press-releases/[^"]+)"', content)
        if pr:
            meta["press_release"] = pr.group(1).decode()
        return Detail(text=x.text, pages=1, meta=meta)

    def ref_for(self, c, d=None):
        k = ofac_ra_key(c.meta.get("ofac_slug", ""), c.issue_date)
        return (k, c.meta.get("ofac_slug"), []) if k else super().ref_for(c, d)


SDN_XML = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.XML"
_SDN_DATE = re.compile(r"^\s*(\d{2})/(\d{2})/(\d{4})\b")


def sdn_publish_info(content: bytes) -> tuple[date | None, int | None]:
    """(Publish_Date, Record_Count) from the head of SDN.XML. Dates are US style MM/DD/YYYY."""
    head = content[:2000].decode("utf-8", "replace")
    m = re.search(r"<Publish_Date>(\d{2})/(\d{2})/(\d{4})</Publish_Date>", head)
    n = re.search(r"<Record_Count>(\d+)</Record_Count>", head)
    d = date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None
    return d, int(n.group(1)) if n else None


class OfacSdn(Adapter):
    """Snapshot of the SDN list. Hash of the extracted text; updated_as_on is the list's Publish_Date."""
    id = "ofac_sdn"
    tier = 1
    kind = "snapshot"
    issuer = "OFAC"
    doc_type = "sanctions_list"
    hosts = ("sanctionslistservice.ofac.treas.gov", "wc2h-sls-prod-public-published.s3.us-gov-west-1.amazonaws.com")
    entity_type = ("OFFSHORE",)
    phase = "D"
    # The SDN list changes most weeks: no new Publish_Date for 30 days means the export stopped updating.
    health = HealthRule(max_consecutive_errors=2, stale_after_days=30, min_items=1)

    def snapshot_targets(self):
        return [SnapshotTarget(url=SDN_XML, ref_raw=None, title="OFAC Specially Designated Nationals (SDN) List",
                               expect="xml")]

    def updated_as_on(self, text):
        # html_text of SDN.XML starts with the Publish_Date value; it is MM/DD/YYYY, which the shared
        # day-first parser would misread.
        m = _SDN_DATE.match(text or "")
        if not m:
            return None
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None

    def ref_for(self, c, d=None):
        return "OFAC SDN LIST", None, []


# ---- SEC -------------------------------------------------------------------------------------------
SEC_PR_RSS = "https://www.sec.gov/news/pressreleases.rss"
SEC_UA_DEFAULT = "raas-compliance-tracker/0.1 (regulatory-update monitor)"
_SEC_REL = re.compile(r"\b(33|34|IA|IC|39|40|AA|BHCA)-(\d{3,7})\b", re.I)
SEC_DROP = re.compile(r"\b(charges?|charged|judgment|settles?|obtains|sentenced|indicted|fraud|halts|bars|"
                      r"enforcement (annual )?results|advisory committee|to host|roundtable|meeting|dialogue|"
                      r"seminar|conference|appoints|names|joins|departs|steal)\b", re.I)


def sec_user_agent() -> str:
    return os.environ.get("SEC_USER_AGENT") or SEC_UA_DEFAULT


def sec_releases(docket_ids: list[str]) -> list[str]:
    """['Release Nos. 33-11455', '34-106873', 'IC-36385', 'File No. S7-2026-39'] -> ['33-11455', '34-106873', 'IC-36385']."""
    out = []
    for x in docket_ids or []:
        if re.match(r"\s*File\s+No", x, re.I):
            continue
        for m in _SEC_REL.finditer(x):
            r = f"{m.group(1).upper()}-{m.group(2)}"
            if r not in out:
                out.append(r)
    return out


def parse_rss(content: bytes) -> list[dict]:
    """Plain RSS 2.0 items as dicts (title, link, description, pubDate, guid)."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(content)
    if root.tag != "rss":
        raise ValueError(f"not RSS: <{root.tag}>")
    items = []
    for it in root.iter("item"):
        items.append({k: _ws(it.findtext(k) or "") for k in ("title", "link", "description", "pubDate", "guid")})
    return items


def _rss_date(s: str) -> date | None:
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).date()
    except (TypeError, ValueError):
        return None


def parse_sec_press(content: bytes) -> list[Candidate]:
    out = []
    for it in parse_rss(content):
        m = re.search(r"/press-releases/(\d{4}-\d{1,4})\b", it["link"])
        out.append(Candidate(url=it["link"], title=it["title"], issue_date=_rss_date(it["pubDate"]),
                             doc_type="press_release",
                             meta={"sec_pr": m.group(1) if m else None, "summary": it["description"]}))
    return out


class SecRules(FederalRegisterAdapter):
    id = "sec_rules"
    tier = 3
    issuer = "SEC"
    doc_type = "sec_rule"
    hosts = ("www.federalregister.gov", "www.sec.gov")
    entity_type = ("OFFSHORE",)
    phase = "D"
    listing_expect = "any"      # one JSON listing and one RSS listing; parse_listing checks the body itself
    health = HealthRule(stale_after_days=30, min_items=1)
    QUERIES = [("fr", [("conditions[agencies][]", "securities-and-exchange-commission"),
                       ("conditions[type][]", "RULE"), ("conditions[type][]", "PRORULE")])]
    BACKFILL_QUERY = QUERIES[0][1]

    def listing_urls(self, since, backfill):
        yield from super().listing_urls(since, backfill)
        if not backfill:
            # www.sec.gov requires a declared User-Agent (rule shared with sec-13f-tracker); hosts.yaml gap 3 s.
            yield "press", SEC_PR_RSS, {"headers": {"User-Agent": sec_user_agent()}}

    def parse_listing(self, content, url):
        body = content.lstrip(b"\xef\xbb\xbf \t\r\n")
        if body[:1] == b"{":
            return parse_fr(content)
        if body[:1] == b"<" and b"<rss" in body[:500]:
            return parse_sec_press(content)
        raise ValueError(f"neither Federal Register JSON nor RSS: {content[:80]!r}")

    def keep(self, c):
        if c.doc_type == "press_release":
            return not SEC_DROP.search(c.title)
        return True

    def detail_url(self, c):
        # hosts.yaml sends the declared User-Agent on every www.sec.gov request, detail pages included.
        return super().detail_url(c)

    def build(self, c, d, pdf_sha, storage_key):
        rec = super().build(c, d, pdf_sha, storage_key)
        if c.doc_type == "press_release" and not rec.text and c.meta.get("summary"):
            rec.text = c.meta["summary"]
        return rec

    def ref_for(self, c, d=None):
        if c.doc_type == "press_release":
            n = c.meta.get("sec_pr")
            return (f"SEC PR {n}", n, []) if n else super().ref_for(c, d)
        rels = sec_releases(c.meta.get("docket_ids") or [])
        fr = self.fr_ref(c)
        correction = (c.meta.get("fr_doc") or "").upper().startswith(("C1-", "C2-"))
        if correction or not rels:
            # a correction shares its release numbers with the document it corrects: key on the FR number
            return (fr, c.ref_raw, []) if fr else super().ref_for(c, d)
        return f"SEC {rels[0]}", rels[0], [f"SEC {r}" for r in rels[1:4]] + ([fr] if fr else [])

    def own_ref(self, norm):
        return norm.startswith(("SEC ", "FR "))


# ---- IRS -------------------------------------------------------------------------------------------
IRS = "https://www.irs.gov"
IRS_NEWS = IRS + "/newsroom/news-releases-for-current-month"
IRS_KEEP = re.compile(
    r"withh[oe]ld|non-?resident|foreign\s+(?:person|investor|individual|account|financial|partner|trust|"
    r"corporation|entit)|W-?8(?:BEN)?|FATCA|chapter\s+[34]\b|\b14(?:41|42|46|71|72)\b|\b871\b|\b6049\b|"
    r"estate\s+tax|gift\s+tax|treaty|treaties|qualified\s+intermediar|information\s+exchange|"
    r"exchange\s+of\s+information|FBAR|expatriat|international\s+(?:taxpayer|filer)|portfolio\s+interest|"
    r"\bPFIC\b|U\.?S\.?\s+source|sourc(?:e|ing)\s+rules|dual[- ]status",
    re.I)
_IRS_KIND = [(re.compile(r"^Notice\s+(\d{4})-(\d+)", re.I), "n", "Notice", "notice"),
             (re.compile(r"^Rev\.?\s*Proc\.?\s+(\d{4})-(\d+)", re.I), "rp", "Rev. Proc.", "revenue_procedure"),
             (re.compile(r"^Rev\.?\s*Rul\.?\s+(\d{4})-(\d+)", re.I), "rr", "Rev. Rul.", "revenue_ruling"),
             (re.compile(r"^Announcement\s+(\d{4})-(\d+)", re.I), "a", "Announcement", "announcement"),
             (re.compile(r"^T\.\s*D\.\s+(\d+)", re.I), None, "T.D.", "treasury_decision"),
             (re.compile(r"^(REG-\d+-\d+)", re.I), None, "REG", "draft_rule")]


def irb_number(d: date) -> str:
    """IRB numbers follow the ISO week of the Monday issue date: 7 Dec 2026 -> '2026-50'."""
    monday = d - timedelta(days=d.weekday())
    return f"{monday.year}-{monday.isocalendar()[1]:02d}"


def irb_url(num: str) -> str:
    return f"{IRS}/irb/{num}_irb"


def parse_irb(content: bytes, url: str) -> list[Candidate]:
    """The HIGHLIGHTS part of an IRB issue: one synopsis per item, with its number and section."""
    tree = HTMLParser(content.decode("utf-8", "replace"))
    pub = tree.css_first("p.pubdate")
    issue_date = parse_date(_ws(pub.text())) if pub else None
    num_node = tree.css_first("div.book h1")
    irb = re.search(r"(\d{4}-\d{1,2})", num_node.text() if num_node else url)
    part = next((p for p in tree.css("div.part") if p.css_first("h1.role-highlights")), None)
    if part is None:
        raise ValueError("IRB highlights not found (layout drift or block page)")
    out = []
    for article in part.css("div.article"):
        sect_h = article.css_first("h2.title")
        section = _ws(sect_h.text()) if sect_h else None
        for s in article.css("div.sect1"):
            h = s.css_first("h2")
            if h is None:
                continue
            head = _ws(h.text())
            ref = re.sub(r",\s*page\s+\d+\.?$", "", head).strip(" .")
            summary = " ".join(_ws(p.text()) for p in s.css("p"))
            xref = s.css_first("a.xref")
            anchor = (xref.attributes.get("href") or "").lstrip("#") if xref else ""
            pdf = None
            doc_type = "irs_guidance"
            for rx, prefix, _, dt in _IRS_KIND:
                m = rx.match(ref)
                if m:
                    doc_type = dt
                    if prefix:
                        pdf = f"{IRS}/pub/irs-drop/{prefix}-{m.group(1)[2:]}-{int(m.group(2)):02d}.pdf"
                    break
            first = re.split(r"(?<=\.)\s", summary, maxsplit=1)[0] if summary else ""
            # The irs-drop PDF is not always posted (rp-26-37 was IRB-only), so it is kept as a hint only:
            # the detail is the item's own article inside the IRB issue page.
            out.append(Candidate(url=f"{url.split('#')[0]}#{anchor}" if anchor else url,
                                 title=f"{ref}: {first[:240]}" if first else ref, issue_date=issue_date,
                                 ref_raw=ref, department=section, doc_type=doc_type,
                                 meta={"irb": irb.group(1) if irb else None, "summary": summary,
                                       "drop_pdf_guess": pdf}))
    return out


def irb_item_text(content: bytes, anchor: str) -> str | None:
    """Text of one item (div.article holding <a name=anchor>) from a full IRB issue page."""
    from ..textx import html_text
    tree = HTMLParser(content.decode("utf-8", "replace"))
    n = tree.css_first(f'a[name="{anchor}"]') or tree.css_first(f'[id="{anchor}"]')
    while n is not None and not (n.tag == "div" and "article" in (n.attributes.get("class") or "").split()):
        n = n.parent
    return html_text(n.html).text if n is not None else None


def parse_irs_news(content: bytes, base_url: str = IRS) -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for item in tree.css("div.field--item"):
        a = item.css_first("div.field_pup_media_document_teaser a")
        ab = item.css_first("div.field--name-field-pup-description-abstract")
        if a is None:
            continue
        abstract = _ws(ab.text()) if ab else ""
        m = re.match(r"(IR-\d{4}-\d+),\s*([A-Za-z]+)\.?\s+(\d{1,2}),\s*(\d{4})", abstract)
        d = None
        if m:
            d = parse_date(f"{m.group(2)[:3]} {m.group(3)}, {m.group(4)}")
        out.append(Candidate(url=absolute(base_url, a.attributes.get("href") or ""), title=_ws(a.text()),
                             issue_date=d, ref_raw=m.group(1) if m else None, doc_type="news_release",
                             meta={"summary": abstract}))
    return out


class IrsGuidance(Adapter):
    id = "irs_guidance"
    tier = 3
    issuer = "IRS"
    doc_type = "irs_guidance"
    hosts = ("www.irs.gov",)
    entity_type = ("LRS", "OFFSHORE")
    phase = "D"
    listing_expect = "html"
    # keep() filters to non-resident topics, so most pages keep nothing: min_items 0 here, and the parsers
    # raise on a page whose structure is missing (layout drift) instead.
    health = HealthRule(stale_after_days=120, min_items=0)

    def listing_urls(self, since, backfill):
        today = date.today()
        if not backfill:
            yield "news", IRS_NEWS, {}
            last_week = today - timedelta(days=7)
            yield f"irb-{irb_number(last_week)}", irb_url(irb_number(last_week)), {}
            if today.weekday() >= 1:    # Monday's IRB is usually up by Tuesday
                yield f"irb-{irb_number(today)}", irb_url(irb_number(today)), {}
            return
        d = max(since or SINCE_FLOOR, SINCE_FLOOR)
        d = d - timedelta(days=d.weekday())
        while d <= today:
            n = irb_number(d)
            yield f"irb-{n}", irb_url(n), {}
            d += timedelta(days=7)

    def parse_listing(self, content, url):
        if "/irb/" in url:
            return parse_irb(content, url)
        return parse_irs_news(content)

    def keep(self, c):
        return bool(IRS_KEEP.search(c.title + " " + c.meta.get("summary", "")))

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        if "#" in c.url:
            text = irb_item_text(content, c.url.split("#", 1)[1])
            if text:
                return Detail(text=text, pages=1)
        from ..textx import html_text
        x = html_text(content, "main")
        return Detail(text=x.text, pages=1)

    def ref_for(self, c, d=None):
        raw = c.ref_raw or ""
        m = re.match(r"IR-(\d{4})-(\d+)$", raw)
        if m:
            return f"IRS IR-{m.group(1)}-{int(m.group(2))}", raw, []
        m = re.match(r"T\.\s*D\.\s+(\d+)$", raw, re.I)
        if m:
            return f"IRS TD {m.group(1)}", raw, []
        m = re.match(r"(REG-\d+-\d+)$", raw, re.I)
        if m:
            return f"IRS {m.group(1).upper()}", raw, []
        return super().ref_for(c, d)

    def own_ref(self, norm):
        return norm.startswith("IRS ")


# ---- FATF (via FinCEN) ---------------------------------------------------------------------------------
FINCEN_NEWS = "https://www.fincen.gov/news/news-releases"
FATF_KEEP = re.compile(r"Financial Action Task Force|\bFATF\b|increased monitoring|call for action|"
                       r"high-risk jurisdictions|AML/CFT\S* deficiencies", re.I)


def parse_fincen_news(content: bytes, base_url: str = "https://www.fincen.gov") -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for art in tree.css("div.fincen-news-article"):
        a = art.css_first(".fincen-news-article__title a")
        t = art.css_first(".fincen-news-article__meta time")
        if a is None:
            continue
        out.append(Candidate(url=absolute(base_url, a.attributes.get("href") or ""), title=_ws(a.text()),
                             issue_date=_iso(t.attributes.get("datetime")) if t else None,
                             doc_type="fatf_statement", meta={"via": "FinCEN"}))
    if not out:
        raise ValueError("FinCEN news list not found (layout drift or block page)")
    return out


class FatfPubs(Adapter):
    id = "fatf_pubs"
    tier = 3
    issuer = "FATF"
    doc_type = "fatf_statement"
    hosts = ("www.fincen.gov",)         # www.fatf-gafi.org: Cloudflare challenge, unreachable without a browser
    entity_type = ("ALL",)
    phase = "D"
    # Plenaries in Feb, Jun and Oct; FinCEN relays them (it skipped June 2026), so allow two missed plenaries.
    health = HealthRule(stale_after_days=270, min_items=0)

    def listing_urls(self, since, backfill):
        yield "latest", FINCEN_NEWS, {}       # FinCEN's date filter and pager are client side: no backfill

    def parse_listing(self, content, url):
        return parse_fincen_news(content)

    def keep(self, c):
        return bool(FATF_KEEP.search(c.title))

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        from ..textx import html_text
        x = html_text(content, "main")
        return Detail(text=x.text, pages=1)


ADAPTERS = [FedRegOisp, OfacActions, OfacSdn, SecRules, IrsGuidance, FatfPubs]
