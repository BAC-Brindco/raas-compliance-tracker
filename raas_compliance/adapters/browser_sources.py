"""MCA notifications and general circulars (mca_notif) and the e-Gazette of India (egazette).

MCA (www.mca.gov.in, Akamai: plain clients get 403, curl_cffi Chrome impersonation gets 200)
    The "Acts & Rules" e-book keeps every notification and general circular in a DMS behind a JSON
    search the page itself calls (no browser needed):
        GET /bin/ebook/dms/searchDoc?searchKeyword=<kw>&searchType=Metadata&flag=global&start=0&length=N
            (Referer: the e-book page, X-Requested-With: XMLHttpRequest)
        -> {"recordsTotal": n, "data": [{"docName": "G.S.R. 968(E)" | "General Circular No.06/2026",
                                         "docLink": "\\"706632417\\"", "docType": "Notifications" | "Circulars"
                                         | "Rules" | ..., "shortDescription": subject}]}
    Rows carry no date. The document is GET /bin/ebook/dms/getdocument?doc=<base64 id>&docCategory=<docType>&type=open
    (a PDF). The issue date is read from the PDF's first page ("Dated: 27th October, 2026",
    "NEW DELHI, TUESDAY, NOVEMBER 3, 2026") and written back onto the candidate.
    Chunks: one keyword search per year ("2026" matches "General Circular No.06/2026" and "... Rules, 2026")
    plus "Limited Liability Partnership" for LLP items whose titles carry no year.

e-Gazette (egazette.gov.in, ASP.NET WebForms, session-bound)
    Search by Ministry is a chain of postbacks: Default.aspx -> SearchMenu.aspx (btnMinistry) ->
    SearchMinistry.aspx?id=<session> (ddlMinistry, ddlmonth, ddlyear, ImgSubmitDetails) -> grid
    gvGazetteList, 15 rows a page, pager postbacks 'Page$N'. One chunk = one ministry and month. The page
    flow is what `needs_browser` covers (raas_compliance.browser.render with steps). `http_listing` walks
    the same chain with the plain client (verified to the first result page on 9 Dec 2026).
    The PDF is https://egazette.gov.in/WriteReadData/<publish year>/<last segment of the gazette id>.pdf.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import date
from urllib.parse import quote

from selectolax.parser import HTMLParser

from .. import refs
from ..browser import PAGE_BREAK
from .base import Adapter, Candidate, Detail, HealthRule, parse_date

BACKFILL_FROM = date(2022, 8, 22)

# ---- MCA ---------------------------------------------------------------------------------------------
MCA = "https://www.mca.gov.in"
MCA_EBOOK = MCA + "/content/mca/global/en/acts-rules/ebooks.html"
MCA_SEARCH = (MCA + "/bin/ebook/dms/searchDoc?draw=1&start=0&length={n}&searchKeyword={kw}"
              "&sortField=Document%20Name&sortOrder=D&searchField=Document%20Name&searchType=Metadata&flag=global")
MCA_DOC = MCA + "/bin/ebook/dms/getdocument?doc={doc}&docCategory={cat}&type=open"
MCA_XHR = {"Referer": MCA_EBOOK, "X-Requested-With": "XMLHttpRequest",
           "Accept": "application/json, text/javascript, */*; q=0.01"}
MCA_TYPES = {"Notifications": "notification", "Circulars": "circular"}
_MONTHS = "january february march april may june july august september october november december".split()
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_PATTERNS = [
    # "NEW DELHI, TUESDAY, NOVEMBER 3, 2026" (gazette masthead)
    re.compile(r"NEW\s+DELHI\s*,\s*(?:[A-Z]+DAY\s*,\s*)?" + _MON + r"\.?\s+(\d{1,2})\s*,\s*((?:19|20)\d{2})", re.I),
    # "Dated: 27th October, 2026", "New Delhi, the 3rd November, 2026", OCR "27\" October"
    re.compile(r"(?:Dated|New\s+Delhi\s*,?\s*the|New\s+Delhi\s*,)\s*:?\s*(?:the\s+)?(\d{1,2})\s*(?:st|nd|rd|th|\"|'|”|’)?\s*"
               + _MON + r"\.?\s*,?\s*((?:19|20)\d{2})", re.I),
    # "Dated: 27.10.2026"
    re.compile(r"Dated\s*:?\s*(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})", re.I),
]


def _month_no(s: str) -> int:
    s = s.lower()[:3]
    return [m[:3] for m in _MONTHS].index(s) + 1


def mca_issue_date(text: str) -> date | None:
    """Issue date printed on the first page of an MCA circular or gazette notification."""
    head = (text or "")[:4000]
    best = None
    for i, rx in enumerate(_DATE_PATTERNS):
        m = rx.search(head)
        if not m:
            continue
        try:
            if i == 0:
                d = date(int(m.group(3)), _month_no(m.group(1)), int(m.group(2)))
            elif i == 1:
                d = date(int(m.group(3)), _month_no(m.group(2)), int(m.group(1)))
            else:
                d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        if best is None or m.start() < best[0]:
            best = (m.start(), d)
    return best[1] if best else None


def parse_mca_search(content: bytes) -> list[Candidate]:
    """Notifications and circulars from the e-book DMS search (JSON). Rules, acts and forms are dropped."""
    d = json.loads(content.decode("utf-8", "replace") if content[:3] != b"\xef\xbb\xbf" else content[3:].decode())
    if not isinstance(d, dict) or "data" not in d:
        raise ValueError("MCA searchDoc answer has no 'data' list (layout drift)")
    out, seen = [], set()
    for row in d["data"] or []:
        typ = (row.get("docType") or "").strip()
        if typ not in MCA_TYPES:
            continue
        doc_id = str(row.get("docLink") or "").strip().strip('"').strip()
        if not doc_id.isdigit() or doc_id in seen:
            continue
        seen.add(doc_id)
        name = re.sub(r"\s+", " ", row.get("docName") or "").strip()
        subject = re.sub(r"\s+", " ", row.get("shortDescription") or "").strip()
        ref_raw = name if refs.normalise(name, issuer="MCA", when=date(2000, 1, 1)) else None
        url = MCA_DOC.format(doc=quote(base64.b64encode(doc_id.encode()).decode()), cat=typ)
        meta = {"mca_doc_id": int(doc_id), "mca_doc_type": typ, "mca_doc_name": name}
        y = re.search(r"\b((?:19|20)\d{2})\s*\.?\s*$", subject) or re.search(r"/((?:19|20)\d{2})\b", name)
        if y:
            meta["year_hint"] = int(y.group(1))
        out.append(Candidate(url=url, title=subject or name, ref_raw=ref_raw, pdf_url=url,
                             doc_type=MCA_TYPES[typ], meta=meta))
    return out


class McaNotifications(Adapter):
    id = "mca_notif"

    def detail_headers(self, c):
        return {"Referer": MCA_EBOOK}

    tier = 2
    issuer = "MCA"
    doc_type = "notification"
    hosts = ("www.mca.gov.in",)
    entity_type = ("LLP", "TRUST")
    listing_expect = "json"
    phase = "D"
    # The JSON search and the PDFs answer the plain client (with curl_cffi impersonation, see hosts.yaml),
    # so no browser is needed; browser.py still allows this host for layout changes that move the list
    # into rendered markup only.
    needs_browser = False
    # min_items 0: a year's search can be empty in the first days of January; parse_mca_search raises
    # on a malformed answer instead, and staleness catches a quiet failure.
    health = HealthRule(max_consecutive_errors=3, stale_after_days=120, min_items=0)
    KEEP = re.compile(r"\b(LLP|Limited\s+Liability\s+Partnership|extension\s+of\s+(?:the\s+)?(?:time|last\s+date|due\s+date)|"
                      r"relaxation|additional\s+fees?|due\s+dates?|last\s+date|Registrar|ROC|Registration\s+Offices|"
                      r"filing|e-?forms?|Compliance\s+Facilitation|Trust|beneficial\s+owner|significant\s+beneficial|"
                      r"strike\s+off|condonation)\b", re.I)

    def listing_urls(self, since, backfill):
        today = date.today()
        if backfill:
            years = range(max((since or BACKFILL_FROM).year, BACKFILL_FROM.year), today.year + 1)
        else:
            years = [today.year - 1, today.year] if today.month <= 2 else [today.year]
        for y in years:
            yield f"y{y}", MCA_SEARCH.format(n=500, kw=y), {"headers": dict(MCA_XHR)}
        yield "llp", MCA_SEARCH.format(n=500, kw=quote("Limited Liability Partnership")), {"headers": dict(MCA_XHR)}

    def parse_listing(self, content, url):
        return parse_mca_search(content)

    def keep(self, c):
        return bool(self.KEEP.search(c.title + " " + (c.meta.get("mca_doc_name") or "")))

    def detail_expect(self, c):
        return "pdf"

    def parse_detail(self, content, c, content_type):
        d = super().parse_detail(content, c, content_type)
        when = mca_issue_date(d.text or "")
        if when:
            d.meta["issue_date_from_pdf"] = when.isoformat()
            if c.issue_date is None:
                c.issue_date = when
        if not c.ref_raw:
            head = (d.text or "")[:1500]
            m = re.search(r"General\s+Circular\s+No\.?\s*\d+\s*/\s*(?:19|20)\d{2}", head, re.I)
            if m:
                d.ref_raw = m.group(0)
        return d

    def _when(self, c: Candidate) -> date | None:
        if c.issue_date:
            return c.issue_date
        y = c.meta.get("year_hint")
        return date(int(y), 1, 1) if y else None     # year only: G.S.R. numbers restart every year

    def ref_for(self, c, d=None):
        when = self._when(c)
        for raw in (c.ref_raw, d.ref_raw if d else None):
            if raw:
                n = refs.normalise(raw, issuer=self.issuer, when=when)
                if n and (when is not None or not n.startswith(("GSR", "SO"))):
                    return n, raw, []
        return refs.noref_key(self.id, c.issue_date, c.title), c.ref_raw, []


# ---- e-Gazette ---------------------------------------------------------------------------------------
EG = "https://egazette.gov.in/"
EG_PDF = EG + "WriteReadData/{year}/{num}.pdf"
# ddlMinistry values on SearchMinistry.aspx (9 Dec 2026)
EG_MINISTRIES = {"18": "Ministry of Finance", "21": "Securities and Exchange Board of India",
                 "80": "Reserve Bank of India"}
EG_FIN_DEPTS = ("Department of Economic Affairs", "Department of Revenue")
_GID = re.compile(r"\bCG-[A-Z]{2}-[EW]-(\d{2})(\d{2})(\d{4})-(\d+)\b")
_FIELDS = ("Ministry", "Department", "Office", "Subject", "metadata", "Category", "PartSection",
           "IssueDate", "PublishDate", "UGID")


def egazette_pdf_url(gazette_id: str) -> str | None:
    m = _GID.search(gazette_id or "")
    return EG_PDF.format(year=m.group(3), num=m.group(4)) if m else None


def parse_egazette_grid(content: bytes) -> list[Candidate]:
    """Rows of gvGazetteList (search results and recent uploads). Accepts several pages joined by PAGE_BREAK."""
    out, seen = [], set()
    for part in content.split(PAGE_BREAK):
        tree = HTMLParser(part.decode("utf-8", "replace"))
        grid = tree.css_first("#gvGazetteList")
        if grid is None:
            continue
        for tr in grid.css("tr"):
            row = {}
            for sp in tr.css("span[id^='gvGazetteList_lbl_']"):
                m = re.match(r"gvGazetteList_lbl_(\w+?)_\d+$", sp.attributes.get("id") or "")
                if m and m.group(1) in _FIELDS:
                    row[m.group(1)] = re.sub(r"\s+", " ", sp.text(strip=True)).strip()
            gid = row.get("UGID", "")
            if not _GID.search(gid) or gid in seen:
                continue
            seen.add(gid)
            pdf = egazette_pdf_url(gid)
            meta = {"gazette_id": gid, "ministry": row.get("Ministry"), "office": row.get("Office"),
                    "category": row.get("Category"), "part_section": row.get("PartSection"),
                    "publish_date": (parse_date(row.get("PublishDate")) or None)}
            if meta["publish_date"]:
                meta["publish_date"] = meta["publish_date"].isoformat()
            if row.get("metadata"):
                meta["gazette_metadata"] = row["metadata"]
            out.append(Candidate(url=pdf, title=row.get("Subject") or gid,
                                 issue_date=parse_date(row.get("IssueDate")) or parse_date(row.get("PublishDate")),
                                 ref_raw=gid, pdf_url=pdf, department=row.get("Department"), meta=meta))
    return out


def egazette_steps(ministry: str, month: int, year: int, max_pages: int = 20) -> list[dict]:
    """Browser steps from the home page to every result page of one ministry and month."""
    return [
        {"click": "a[href='SearchMenu.aspx']"},
        {"click": "#btnMinistry"},
        {"select": "#ddlMinistry", "value": ministry},
        {"select": "#ddlmonth", "value": str(month)},
        {"select": "#ddlyear", "value": str(year)},
        {"click": "#ImgSubmitDetails"},
        {"snapshot": True},
        {"pages": "#gvGazetteList a[href*=\"'Page$${n}'\"]", "max": max_pages},   # ${n} -> 2, 3, ...
    ]


def _months(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


class EGazette(Adapter):
    """Tier 2 confirmation source: gazette copies of items pulled elsewhere (DEA, Revenue, SEBI, RBI)."""
    id = "egazette"
    tier = 2
    issuer = "GOI"
    doc_type = "gazette_notification"
    hosts = ("egazette.gov.in",)
    entity_type = ("ALL",)
    phase = "D"
    needs_browser = True
    # A ministry can publish nothing in a month (RBI often does), so a page with no rows is not drift.
    health = HealthRule(max_consecutive_errors=3, stale_after_days=45, min_items=0)

    def listing_urls(self, since, backfill):
        today = date.today()
        if backfill:
            months = list(_months(max(since or BACKFILL_FROM, BACKFILL_FROM), today))
        else:
            prev = date(today.year - 1, 12, 1) if today.month == 1 else date(today.year, today.month - 1, 1)
            months = [(prev.year, prev.month), (today.year, today.month)]
        for y, m in months:
            for mid in EG_MINISTRIES:
                yield (f"{mid}:{y:04d}-{m:02d}", EG,
                       {"browser": {"steps": egazette_steps(mid, m, y), "timeout": 60000}})

    def parse_listing(self, content, url):
        return parse_egazette_grid(content)

    def keep(self, c):
        if (c.meta.get("ministry") or "") == EG_MINISTRIES["18"]:
            return (c.department or "") in EG_FIN_DEPTS
        return True

    def detail_expect(self, c):
        return "pdf"

    def ref_for(self, c, d=None):
        """Gazette id first; G.S.R./S.O. numbers printed in the text become aliases, so the gazette copy
        links to the same item pulled from DEA, CBDT, SEBI or RBI."""
        n = refs.normalise(c.ref_raw or "", issuer=self.issuer)
        if not n:
            return super().ref_for(c, d)
        aliases: list[str] = []
        if d and d.text:
            for f in refs.find_refs(d.text[:4000], issuer=self.issuer, when=c.issue_date):
                if f.norm.startswith(("GSR", "SO")) and f.norm not in aliases:
                    aliases.append(f.norm)
                if len(aliases) >= 3:
                    break
        return n, c.ref_raw, aliases

    # ---- plain-client fallback (no browser): the same postback chain ---------------------------------
    @staticmethod
    def http_listing(http, ministry: str, month: int, year: int, max_pages: int = 20) -> bytes:
        """Walk home -> SearchMenu -> SearchMinistry -> results (-> pager) with `raas_compliance.http.Http`.
        Returns the result pages joined by PAGE_BREAK, ready for parse_listing."""
        def hidden(content: bytes) -> dict:
            t = HTMLParser(content.decode("utf-8", "replace"))
            return {i.attributes.get("name"): i.attributes.get("value") or ""
                    for i in t.css("input[type=hidden]") if i.attributes.get("name")}

        r = http.get(EG, source="egazette", expect="html", conditional=False, archive=False)
        r = http.get(EG + "SearchMenu.aspx", source="egazette", expect="html", conditional=False, archive=False,
                     headers={"Referer": EG})
        r = http.post_form(r.final_url, {**hidden(r.content), "btnMinistry": "Search by Ministry"},
                           source="egazette", archive=False, headers={"Referer": r.final_url})
        form = {"ddlMinistry": ministry, "rdb_Option": "0", "ddlmonth": str(month), "ddlyear": str(year)}
        r = http.post_form(r.final_url, {**hidden(r.content), **form, "__EVENTTARGET": "ddlMinistry"},
                           source="egazette", archive=False, headers={"Referer": r.final_url})
        r = http.post_form(r.final_url, {**hidden(r.content), **form, "ImgSubmitDetails.x": "20",
                                         "ImgSubmitDetails.y": "10"},
                           source="egazette", headers={"Referer": r.final_url})
        pages = [r.content]
        for n in range(2, max_pages + 1):
            if f"Page${n}".encode() not in r.content:
                break
            r = http.post_form(r.final_url, {**hidden(r.content), **form, "__EVENTTARGET": "gvGazetteList",
                                             "__EVENTARGUMENT": f"Page${n}"},
                               source="egazette", headers={"Referer": r.final_url})
            pages.append(r.content)
        return PAGE_BREAK.join(pages)


ADAPTERS = [McaNotifications, EGazette]
