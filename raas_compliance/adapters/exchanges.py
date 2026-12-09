"""Exchange circulars (Phase D): NSE incl. NSE Clearing (B1, B2, B6), NSE IX (B10), India INX (B11).

NSE (www.nseindia.com, impersonated per hosts.yaml)
    JSON  /api/circulars?fromDate=dd-mm-yyyy&toDate=dd-mm-yyyy   every department, NSE and NSE Clearing.
    A cold curl_cffi Chrome session gets 200 JSON without the cookie warm-up (checked 9 Dec 2026), so the
    vendored NSESession is not needed. The site now redirects www.nseindia.com to www.nseindia.in.
    One circular is listed once per department it went to (same circDisplayNo); rows are merged.
    PDFs: nsearchives.nseindia.com/content/circulars/<DEPT><NNNNN>.pdf|.zip (the archive fallback). The
    JSON links to nsearchives.nseindia.in; the .com host serves the same file and is the one in hosts.yaml.
    Ref: NSE/<DEPT>/<NNNNN> ("Download Ref No"). NSE Clearing prints NCL/CMPT/NNNNN; numbers are one
    series across NSE and NCL, so NCL refs are keyed as NSE/<DEPT>/<NNNNN> (refs.normalise has no NCL form).
    The PDF also prints "Circular Ref. No: NNNN/YYYY", kept in meta["circular_ref_no"].
    Consolidated master circulars: /static/resources/consolidated-master-circulars (server-rendered table).

NSE IX (www.nseix.com, React site, plain client works)
    JSON  /api/circulars?fromdate=dd-mm-yyyy&todate=dd-mm-yyyy   NSE IFSC and NSE IFSC Clearing (NICCL).
    Ref: NSEIFSC/TRADE/2892, NICCL/C&S/1234 (download ref). The PDF's "Circular Ref. No: 379/2026" runs per
    company and would collide between NSE IFSC and NICCL, so it is kept in meta only.

India INX (www.indiainx.com, ASP.NET grid, 10 rows a page, plain client works)
    GET  /markets/Circulars.aspx (10 newest). Backfill: postback with rbPeriod start/end (dd/mm/yyyy).
    The client's postback is one GET + one POST, so the grid's Next Page (needs the post-search
    viewstate) is not reachable; backfill uses 4-day windows, which stay under 10 rows. A full window is
    flagged in meta["inx_window_full"]. Ref: 20261207-1 (same scheme as BSE notices), keyed "INX 20261207-1".
    robots.txt disallows /download/ only; circular PDFs live under /circulars/.

MCX and MCXCCL are not built: both robots.txt files say `User-agent: * Disallow: /` (Googlebot only).
NCDEX is dropped by the source map.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta

from selectolax.parser import HTMLParser

from .base import Adapter, Candidate, Detail, HealthRule, absolute, parse_date

BACKFILL_FROM = date(2022, 8, 22)   # FLAGS F-01
_MAX_ZIP_MEMBER = 60 * 1024 * 1024


def _today() -> date:
    return date.today()


def month_windows(start: date, end: date, days: int = 31):
    while start <= end:
        stop = min(end, start + timedelta(days=days - 1))
        yield start, stop
        start = stop + timedelta(days=1)


def zip_main_pdf(content: bytes, stem: str | None = None) -> bytes | None:
    """The circular PDF inside an exchange zip: the member named like the zip, else the first PDF."""
    try:
        z = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return None
    pdfs = [i for i in z.infolist() if i.filename.lower().endswith(".pdf") and i.file_size <= _MAX_ZIP_MEMBER]
    if not pdfs:
        return None
    if stem:
        named = [i for i in pdfs if i.filename.rsplit("/", 1)[-1].lower().startswith(stem.lower())]
        if named:
            return z.read(named[0])
    return z.read(pdfs[0])


_CIRC_REF_NO = re.compile(r"Circular\s+Ref\.?\s*No\.?\s*:?\s*(\d+/(?:19|20)\d{2})", re.I)
_DOWNLOAD_REF = re.compile(r"Download\s+Ref\.?\s*No\.?\s*:?\s*([A-Z]+/[A-Z&]+/\d+)", re.I)


class ExchangeAdapter(Adapter):
    """Shared detail handling: PDF or zip (circular PDF inside, plus annexures)."""
    phase = "D"
    listing_expect = "json"

    def detail_url(self, c):
        return c.pdf_url

    def detail_expect(self, c):
        return "pdf" if (c.pdf_url or "").lower().endswith(".pdf") else "any"

    def parse_detail(self, content, c, content_type):
        from ..textx import pdf_text
        meta = {}
        pdf = content
        if content[:2] == b"PK":
            stem = (c.pdf_url or "").rsplit("/", 1)[-1].rsplit(".", 1)[0] or None
            pdf = zip_main_pdf(content, stem)
            meta["zip"] = True
            if pdf is None:
                return Detail(meta={**meta, "zip_without_pdf": True})
        if pdf[:4] != b"%PDF":
            return super().parse_detail(content, c, content_type)
        x = pdf_text(pdf)
        head = x.text[:3000]
        m = _CIRC_REF_NO.search(head)
        if m:
            meta["circular_ref_no"] = m.group(1)
        m = _DOWNLOAD_REF.search(head)
        if m:
            meta["download_ref_no"] = m.group(1).upper()
        return Detail(text=x.text, pages=x.pages, meta=meta)


# ---- NSE -------------------------------------------------------------------------------------------
NSE_API = "https://www.nseindia.com/api/circulars?fromDate={f}&toDate={t}"
NSE_ARCHIVE = "https://nsearchives.nseindia.com/content/circulars/{dept}{num}.{ext}"
NSE_MASTER = "https://www.nseindia.com/static/resources/consolidated-master-circulars"
_NSE_NO = re.compile(r"^\s*(?:NSE|NCL)\s*/\s*([A-Z]+)\s*/\s*(\d{3,7})\s*$", re.I)
_NSE_FILE = re.compile(r"^([A-Z]+?)(\d{3,7})\.(pdf|zip)$", re.I)

# Member-only circulars (B2): Member Service, Inspection and Compliance departments.
NSE_MEMBER_DEPTS = {"MSD", "INSP", "COMP", "CMPL"}
NSE_MEMBER_DEPT_NAMES = ("Member Service Department", "Inspection & Compliance")
NSE_ASSET = {"Commodity Derivatives": "COMMODITY", "Currency Derivatives": "FX", "Futures & Options": "DERIVATIVES",
             "Capital Market (Equities) Trade": "EQUITY", "Debt Segment": "DEBT", "Mutual Fund": "MF",
             "Securities Lending & Borrowing Scheme": "EQUITY", "Electronic Gold Receipt": "COMMODITY",
             "NSE Clearing - Capital Market": "EQUITY"}


def nse_dept_num(row: dict) -> tuple[str, str] | None:
    m = _NSE_NO.match(row.get("circDisplayNo") or "")
    if m:
        return m.group(1).upper(), m.group(2)
    m = _NSE_FILE.match(row.get("circFilename") or "")
    if m:
        return m.group(1).upper(), m.group(2)
    return None


def parse_nse_json(content: bytes) -> list[Candidate]:
    d = json.loads(content)
    rows = d.get("data", []) if isinstance(d, dict) else d
    by_no: dict[str, Candidate] = {}
    for r in rows:
        dn = nse_dept_num(r)
        if not dn:
            continue
        dept, num = dn
        ext = (r.get("fileExt") or (r.get("circFilename") or "x.pdf").rsplit(".", 1)[-1]).lower()
        key = f"NSE/{dept}/{num}"
        dept_name = (r.get("circDepartment") or "").strip()
        if key in by_no:
            c = by_no[key]
            if dept_name and dept_name not in c.meta["departments"]:
                c.meta["departments"].append(dept_name)
                c.department = "; ".join(c.meta["departments"])
            continue
        try:
            issued = datetime.strptime(r.get("cirDate") or "", "%Y%m%d").date()
        except ValueError:
            issued = parse_date(r.get("cirDisplayDate"))
        pdf = NSE_ARCHIVE.format(dept=dept, num=num, ext=ext if ext in ("pdf", "zip") else "pdf")
        by_no[key] = Candidate(
            url=pdf, title=re.sub(r"\s+", " ", r.get("sub") or "").strip(), issue_date=issued, ref_raw=key,
            pdf_url=pdf, department=dept_name or None,
            meta={"display_no": (r.get("circDisplayNo") or "").strip(), "company": r.get("circCompany"),
                  "category": r.get("circCategory"), "file_dept": dept, "departments": [dept_name] if dept_name else [],
                  "file_ext": ext})
    return list(by_no.values())


class NseCirculars(ExchangeAdapter):
    """B1 + B2 + B6: every NSE and NSE Clearing department through one JSON listing."""
    id = "nse_circ"
    tier = 1
    issuer = "NSE"
    doc_type = "circular"
    hosts = ("www.nseindia.com", "nsearchives.nseindia.com")
    entity_type = ("ALL", "MEMBER")
    health = HealthRule(stale_after_days=5, min_items=5)
    window_days = 7
    # Per-security operational notices (listings, suspensions, surveillance shortlists, corporate-action
    # adjustments, mock sessions, orders against named members). Hundreds a month and not rule-making.
    NOISE = re.compile(
        r"^\s*(?:Listing (?:of|and trading|& Trading)|Applicability of (?:Additional|Short[- ]Term|Enhanced|Surveillance)|"
        r"Trade for Trade|Mock (?:trading|session|and Live)|Live trading sessions?|List of Securities|Revised list of|"
        r"Suspension of trading|Revocation of suspension|Cancellation of suspension|Recommencement of trading|"
        r"Early Pay-in of|Change in (?:ISIN|name|the name|symbol|scheme name)|Adjustment of|BONUS:|Face Value Split|"
        r"Measure in respect|Graded Surveillance|Revised MWPL|Scrips not available|Changes in price bands|"
        r"(?:Final|SEBI|SAT) [Oo]rder in|Order in the matter|SEBI directions pursuant to SEBI order|"
        r"Performance/return claimed|Launch of .+(?:ETF|Fund|NFO)|Availability of .+ on NSE MF|"
        r"Extension of NFO|Revision of allotment date|Merger of certain schemes|Revoke of Temporary|"
        r"Temporary (?:Suspension|restriction)|Settlement Calendar for Offer for Sale|Downtime due to maintenance)"
        r"|\bNSE MF Invest Platform\b", re.I)

    def listing_urls(self, since, backfill):
        today = _today()
        if not backfill:
            start = min(since or today, today - timedelta(days=self.window_days))
            yield "latest", NSE_API.format(f=start.strftime("%d-%m-%Y"), t=today.strftime("%d-%m-%Y")), {}
            return
        for a, b in month_windows(since or BACKFILL_FROM, today):
            yield f"{a.isoformat()}:{b.isoformat()}", NSE_API.format(f=a.strftime("%d-%m-%Y"), t=b.strftime("%d-%m-%Y")), {}

    def parse_listing(self, content, url):
        return parse_nse_json(content)

    def keep(self, c):
        return not self.NOISE.search(c.title)

    def own_ref(self, norm):
        return norm.startswith("NSE/")

    @staticmethod
    def member_only(c: Candidate) -> bool:
        if c.meta.get("file_dept") in NSE_MEMBER_DEPTS:
            return True
        depts = c.meta.get("departments") or []
        return bool(depts) and all(d in NSE_MEMBER_DEPT_NAMES for d in depts)

    def build(self, c, d, pdf_sha, storage_key):
        rec = super().build(c, d, pdf_sha, storage_key)
        if self.member_only(c):
            rec.entity_type = ["MEMBER"]
        assets = sorted({NSE_ASSET[x] for x in c.meta.get("departments", []) if x in NSE_ASSET})
        if assets:
            rec.asset_class = assets
        return rec


def parse_nse_master(content: bytes, base_url: str = NSE_MASTER) -> list[Candidate]:
    """Rows: date, department, download ref (NSE/CMTR/73927 or NCL/CMPT/73996), subject linked to the PDF/zip.
    A ref outside the NSE|NCL/<DEPT>/<N> form (the listed-companies master circular, NSE/CML/2026/10) gets
    no ref_raw: refs.normalise would read it as NSE/CML/2026."""
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for tr in tree.css("tr"):
        tds = tr.css("td")
        a = tr.css_first("a")
        if len(tds) < 4 or a is None:
            continue
        shown = re.sub(r"\s+", "", tds[2].text(strip=True))
        m = _NSE_NO.match(shown)
        dept_name = re.sub(r"\s+", " ", tds[1].text(strip=True))
        href = absolute(base_url, a.attributes.get("href") or "")
        out.append(Candidate(url=href, title=re.sub(r"\s+", " ", a.text(strip=True)),
                             issue_date=parse_date(tds[0].text(strip=True)),
                             ref_raw=f"NSE/{m.group(1).upper()}/{m.group(2)}" if m else None, pdf_url=href,
                             department=dept_name or None,
                             meta={"display_no": shown, "file_dept": m.group(1).upper() if m else None,
                                   "departments": [x.strip() for x in dept_name.split(" / ") if x.strip()]}))
    return out


class NseMasterCirculars(NseCirculars):
    """NSE and NSE Clearing consolidated / master circulars, one per segment, re-issued about once a year."""
    id = "nse_master_circ"
    doc_type = "master_circular"
    listing_expect = "html"
    health = HealthRule(stale_after_days=450, min_items=10)

    def listing_urls(self, since, backfill):
        yield "all", NSE_MASTER, {}

    def parse_listing(self, content, url):
        return parse_nse_master(content)

    def keep(self, c):
        return True


# ---- NSE IX ----------------------------------------------------------------------------------------
NSEIX_API = "https://www.nseix.com/api/circulars?fromdate={f}&todate={t}"
_NSEIX_NO = re.compile(r"^(NSEIFSC|NICCL)/([A-Z&]+)/(\d+)$", re.I)


def nseix_ref(raw: str | None) -> str | None:
    """'NSEIFSC\\r/TRADE/2892' -> 'NSEIX NSEIFSC/TRADE/2892'. refs.normalise has no pattern for this yet."""
    s = re.sub(r"\s+", "", raw or "").upper()
    m = _NSEIX_NO.match(s)
    return f"NSEIX {m.group(1)}/{m.group(2)}/{int(m.group(3))}" if m else None


def parse_nseix_json(content: bytes) -> list[Candidate]:
    rows = json.loads(content)
    if isinstance(rows, dict):
        rows = rows.get("data", [])
    out = []
    for r in rows:
        link = (r.get("CIRC_FILELINK") or "").strip()
        if not link:
            continue
        no = re.sub(r"\s+", "", r.get("CIRCULAR_NO") or "")
        out.append(Candidate(url=link, title=re.sub(r"\s+", " ", r.get("CIRC_SUBJECT") or "").strip(),
                             issue_date=parse_date(r.get("CIRCDATE")), ref_raw=no or None, pdf_url=link,
                             department=(r.get("CC_COMPANY_NAME") or "").strip() or None,
                             meta={"display_no": no, "attachment": r.get("CIRC_ATTACHMENT")}))
    return out


class NseIxCirculars(ExchangeAdapter):
    """B10: NSE IFSC and NSE IFSC Clearing circulars."""
    id = "nseix_circ"
    tier = 2
    issuer = "NSEIX"
    doc_type = "circular"
    hosts = ("www.nseix.com",)
    entity_type = ("GIFT", "LRS")
    health = HealthRule(stale_after_days=10, min_items=3)
    window_days = 14

    def listing_urls(self, since, backfill):
        today = _today()
        if not backfill:
            start = min(since or today, today - timedelta(days=self.window_days))
            yield "latest", NSEIX_API.format(f=start.strftime("%d-%m-%Y"), t=today.strftime("%d-%m-%Y")), {}
            return
        for a, b in month_windows(since or BACKFILL_FROM, today):
            yield f"{a.isoformat()}:{b.isoformat()}", NSEIX_API.format(f=a.strftime("%d-%m-%Y"), t=b.strftime("%d-%m-%Y")), {}

    def parse_listing(self, content, url):
        return parse_nseix_json(content)

    def ref_for(self, c, d=None):
        n = nseix_ref(c.ref_raw)
        if n:
            return n, c.ref_raw, []
        n = nseix_ref((d.meta.get("download_ref_no") if d else None))
        if n:
            return n, d.meta["download_ref_no"], []
        return super().ref_for(c, d)

    def own_ref(self, norm):
        return norm.startswith("NSEIX")


# ---- India INX -------------------------------------------------------------------------------------
INX = "https://www.indiainx.com/markets/Circulars.aspx"
_P = "ctl00$ContentPlaceHolder1$"
_INX_NO = re.compile(r"^((?:19|20)\d{6})-(\d+)$")


def inx_ref(raw: str | None) -> str | None:
    m = _INX_NO.match((raw or "").strip())
    return f"INX {m.group(1)}-{int(m.group(2))}" if m else None


def parse_inx(content: bytes, base_url: str = INX) -> list[Candidate]:
    s = content.decode("utf-8", "replace")
    tree = HTMLParser(s)
    table = tree.css_first("table#grdCircular") or tree.css_first("table[id$=grdCircular]")
    out = []
    for tr in (table.css("tr") if table else []):
        tds = tr.css("td")
        a = tr.css_first("a")
        if len(tds) < 6 or a is None:
            continue
        href = absolute(base_url, (a.attributes.get("href") or "").replace("\\", "/"))
        no = tds[1].text(strip=True)
        out.append(Candidate(url=href, title=re.sub(r"\s+", " ", a.text(strip=True)).replace("�", " ").strip(),
                             issue_date=parse_date(tds[0].text(strip=True)), ref_raw=no or None,
                             pdf_url=href if href.lower().endswith(".pdf") else None,
                             department=tds[4].text(strip=True) or None,
                             meta={"segment": tds[3].text(strip=True), "category": tds[4].text(strip=True),
                                   "product": tds[5].text(strip=True)}))
    nxt = re.search(r'name="ctl00\$ContentPlaceHolder1\$btnNext"[^>]*>', s)
    if len(out) >= 10 and nxt and "disabled" not in nxt.group(0):
        for c in out:
            c.meta["inx_window_full"] = True
    return out


class IndiaInxCirculars(ExchangeAdapter):
    """B11, Tier 3: India INX (and India ICC) circulars."""
    id = "indiainx_circ"
    tier = 3
    issuer = "INX"
    doc_type = "circular"
    hosts = ("www.indiainx.com",)
    entity_type = ("GIFT", "LRS")
    listing_expect = "html"
    health = HealthRule(stale_after_days=21, min_items=5)
    window_days = 4

    def listing_urls(self, since, backfill):
        if not backfill:
            yield "latest", INX, {}
            return
        for a, b in month_windows(since or BACKFILL_FROM, _today(), days=self.window_days):
            fields = {_P + "optradio": "rbPeriod", _P + "txtstartdate": a.strftime("%d/%m/%Y"),
                      _P + "txtenddate": b.strftime("%d/%m/%Y"), _P + "txtnoticeno": "", _P + "ddsegment": "0",
                      _P + "ddproduct": "0", _P + "ddcategory": "0", _P + "txtsubject": "", _P + "btnsearch": "Search"}
            yield f"{a.isoformat()}:{b.isoformat()}", INX, {"aspnet": fields}

    def parse_listing(self, content, url):
        # A backfill window with 10 rows and Next enabled may be cut short (meta["inx_window_full"]).
        return parse_inx(content)

    def ref_for(self, c, d=None):
        n = inx_ref(c.ref_raw)
        if n:
            return n, c.ref_raw, []
        return super().ref_for(c, d)

    def own_ref(self, norm):
        return norm.startswith("INX")


ADAPTERS = [NseCirculars, NseMasterCirculars, NseIxCirculars, IndiaInxCirculars]
