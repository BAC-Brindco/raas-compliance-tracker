"""Depositories (NSDL, CDSL) and AMFI. Phase D. None is polled by another system.

NSDL (nsdl.com; the old nsdl.co.in host serves an expired TLS certificate and is not used)
    The DP circulars page is a Next.js shell; its listing comes from the site's own JSON API:
        https://nsdl.com/web/api/v1/circular/typewise/pdflist?type=<type>&limit=N&page=P[&search=][&year=]
    page is 0-based, newest first. type participant-circular-dp holds policy circulars together with
    tender-offer notices, training notices and zip bundles of corporate-action circulars, so the
    request carries search=Policy (server side) and `keep` drops the rest. The master circular is
    type master-circular (one PDF a year plus a zip of annexures). No RSS feed exists.
    The title carries the number: "2026-0191-Policy-<subject>" is NSDL/POLICY/2026/0191,
    "2026-0010-SPEED-e-Policy-..." is NSDL/SPEED-e/POLICY/2026/0010 and "2022-0003-Policy-DDP-..."
    is NSDL/POLICY/DDP/2022/0003 (checked against the printed "Circular No.:" on the PDFs).

CDSL (www.cdslindia.com)
    /eservices/Publications/Communique serves every active DP communique since 1999 in one table
    (about 12,700 rows, 7 MB). The filter form posts with an antiforgery token after the same GET,
    so the full page is read once a day (a conditional GET when the server allows it).
    Detail: /eservices/Publications/DownloadFile?eventID=DP2026-843&method=communique (a PDF).
    Number DP2026-843 is the dedupe key; the printed CDSL/OPS/DP/POLCY/2026/843 is kept as an alias.

AMFI (www.amfiindia.com)
    /circulars is a Next.js page whose flight data holds both tabs ("AMFI Best Practice Guidelines
    flowing from SEBI Circular" = amfiCirculars, "Other AMFI Best Practice Guidelines" =
    otherCirculars), every item since 2003, with reference ("135/ BP/ 123/ 2025-26"), date and links.
    The first link is the circular PDF (recent ones are scans with no text layer).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import quote

from selectolax.parser import HTMLParser

from .. import refs
from .base import Adapter, Candidate, Detail, HealthRule, absolute, parse_date

BACKFILL_FROM = date(2022, 8, 22)   # FLAGS F-01


def _slash_norm(s: str) -> str:
    """Upper-case, no spaces, leading zeros stripped from all-digit segments (as refs does)."""
    s = re.sub(r"\s+", "", s.upper())
    return "/".join("-".join(str(int(p)) if p.isdigit() else p for p in seg.split("-")) for seg in s.split("/"))


# ---- NSDL --------------------------------------------------------------------------------------
NSDL_API = "https://nsdl.com/web/api/v1/circular/typewise/pdflist"
NSDL_DP = "participant-circular-dp"
NSDL_MC = "master-circular"
# "2026-0191-Policy-...", "2026-0133 -Policy - ...", "2026-0010-SPEED-e-Policy-...", "2022-0003-Policy-DDP-..."
_NSDL_TITLE = re.compile(r"^\s*((?:19|20)\d{2})\s*-\s*(\d{2,5})\s*-\s*(SPEED-e\s*-\s*Policy|Policy(?:\s*-\s*DDP\b)?)"
                         r"\s*-?\s*(.*)$", re.I | re.S)
# Printed form on the PDF: "Circular No.: NSDL/POLICY/2026/0191", "NSDL/SPEED-e/POLICY/2026/0010"
_NSDL_PRINTED = re.compile(r"Circular\s+No\.?\s*:?\s*(NSDL/[A-Za-z\-]+(?:/[A-Za-z]+)*/(?:19|20)\d{2}/\d+)", re.I)
_NSDL_REF = re.compile(r"^NSDL/([A-Za-z\-]+(?:/[A-Za-z]+)*)/((?:19|20)\d{2})/(\d+)$", re.I)
_MC_YEAR = re.compile(r"Master\s+Circular\s+for\s+Participants\s*[-–—]?\s*((?:19|20)\d{2})", re.I)


def nsdl_ref_from_title(title: str) -> str | None:
    """'2026-0010-SPEED-e-Policy-Availability ...' -> 'NSDL/SPEED-e/POLICY/2026/0010'."""
    m = _NSDL_TITLE.match(title or "")
    if not m:
        return None
    kind = re.sub(r"\s+", "", m.group(3)).upper()
    segs = {"SPEED-E-POLICY": "SPEED-e/POLICY", "POLICY-DDP": "POLICY/DDP"}.get(kind, "POLICY")
    return f"NSDL/{segs}/{m.group(1)}/{m.group(2)}"


def nsdl_subject(title: str) -> str:
    m = _NSDL_TITLE.match(title or "")
    return re.sub(r"\s+", " ", m.group(4)).strip(" -") if m and m.group(4).strip(" -") else title


def nsdl_norm(raw: str | None) -> str | None:
    """Canonical NSDL ref, the same shape refs.normalise gives NSDL/POLICY/2026/0191 ('NSDL/POLICY/2026/191'),
    extended to the multi-segment series refs' nsdl pattern does not cover (SPEED-e/POLICY, POLICY/DDP)."""
    if not raw:
        return None
    m = _NSDL_REF.match(refs.clean(raw))
    if m:
        return _slash_norm(f"NSDL/{m.group(1)}/{m.group(2)}/{m.group(3)}")
    return refs.normalise(raw, issuer="NSDL")


def _nsdl_date(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), "%d %B %Y").date()
    except ValueError:
        return parse_date(s)


def parse_nsdl_json(content: bytes) -> list[Candidate]:
    d = json.loads(content.decode("utf-8"))
    out = []
    for x in d.get("data") or []:
        f = x.get("file") or {}
        url = f.get("file_url") or x.get("external_link")
        title = re.sub(r"\s+", " ", x.get("pdf_title") or "").strip()
        if not url or not title:
            continue
        ext = (f.get("extension") or url.rsplit(".", 1)[-1]).lower()
        m = re.search(r"/nsdl/((?:19|20)\d{2})-(\d{2})/", url)
        meta = {"nsdl_nid": int(x["nid"]) if str(x.get("nid", "")).isdigit() else x.get("nid"), "extension": ext}
        if m:
            meta["uploaded_month"] = f"{m.group(1)}-{m.group(2)}"
        ref = nsdl_ref_from_title(title)
        out.append(Candidate(url=url, title=nsdl_subject(title) if ref else title, issue_date=_nsdl_date(x.get("date")),
                             ref_raw=ref, pdf_url=url if ext == "pdf" else None, meta=meta))
    return out


class NsdlCirculars(Adapter):
    """NSDL policy circulars to DPs plus the yearly Master Circular for Participants."""
    id = "nsdl_circ"
    tier = 2
    issuer = "NSDL"
    doc_type = "circular"
    hosts = ("nsdl.com",)
    entity_type = ("ALL",)
    listing_expect = "json"
    phase = "D"
    # About 240 policy circulars a year. The master-circular chunk lists 3 PDFs, hence min_items 3.
    health = HealthRule(stale_after_days=21, min_items=3)

    @staticmethod
    def _url(type_: str, page: int = 0, limit: int = 50, search: str | None = None, year: int | None = None) -> str:
        u = f"{NSDL_API}?type={type_}&limit={limit}&page={page}"
        if search:
            u += f"&search={quote(search)}"
        if year:
            u += f"&year={year}"
        return u

    def listing_urls(self, since, backfill):
        yield "mc", self._url(NSDL_MC, limit=20), {}
        if not backfill:
            yield "dp", self._url(NSDL_DP, search="Policy"), {}
            return
        start = max(since or BACKFILL_FROM, BACKFILL_FROM)
        for year in range(start.year, date.today().year + 1):
            # 2023-2026 carried 220 to 420 rows a year in all; 'Policy' rows are fewer than 300.
            for page in range(0, 5):
                yield f"dp:{year}:{page}", self._url(NSDL_DP, page=page, limit=100, search="Policy", year=year), {}

    def parse_listing(self, content, url):
        cands = parse_nsdl_json(content)
        if f"type={NSDL_MC}" in url:
            for c in cands:
                c.doc_type = "master_circular"
                m = _MC_YEAR.search(c.title)
                if m:
                    c.meta["mc_year"] = int(m.group(1))
        return cands

    def keep(self, c):
        if c.meta.get("extension") != "pdf":           # zip bundles and annexure zips: no text to index
            return False
        if c.doc_type == "master_circular":
            return True
        # Only numbered policy circulars: tender-offer notices, training notices and corporate-action
        # bundles carry no Policy number. A separate annexure PDF repeats its circular's number.
        if not c.ref_raw or re.match(r"annexure", c.title, re.I):
            return False
        return c.issue_date is None or c.issue_date >= BACKFILL_FROM

    def detail_url(self, c):
        return c.pdf_url

    def parse_detail(self, content, c, content_type):
        d = super().parse_detail(content, c, content_type)
        m = _NSDL_PRINTED.search((d.text or "")[:3000])
        if m:
            d.ref_raw = m.group(1)
        return d

    def ref_for(self, c, d=None):
        if c.doc_type == "master_circular":
            # The yearly master circular has no circular number of its own; key on its edition year.
            y = c.meta.get("mc_year")
            if y:
                return f"NSDL MASTER CIRCULAR PARTICIPANTS/{y}", c.ref_raw, []
            return refs.noref_key(self.id, c.issue_date, c.title), None, []
        n = nsdl_norm(c.ref_raw)
        aliases: list[str] = []
        printed = nsdl_norm(d.ref_raw) if d and d.ref_raw else None
        if n:
            if printed and printed != n:
                aliases.append(printed)
            return n, c.ref_raw, aliases
        if printed:
            return printed, d.ref_raw, aliases
        return super().ref_for(c, d)

    def own_ref(self, norm):
        return norm.startswith("NSDL")


# ---- CDSL --------------------------------------------------------------------------------------
CDSL = "https://www.cdslindia.com/eservices/Publications/Communique"
CDSL_BASE = "https://www.cdslindia.com/eservices/Publications/"
_CDSL_NO = re.compile(r"^DP\s*-?\s*(\d{3,4})\s*[-/]\s*(\d+)$", re.I)
_CDSL_LONG = re.compile(r"\bCDSL/[A-Z0-9/\-]+?/(?:19|20)\d{2}/(\d+)\b", re.I)


def cdsl_number(raw: str, when: date | None) -> str | None:
    """'DP2026-843' as printed. Repairs two forms seen in the table: 'DP2026/20' and a short year
    'DP202-658' (dated 2025) when the issue date's year starts with the printed digits."""
    m = _CDSL_NO.match((raw or "").strip())
    if not m:
        return None
    y, n = m.group(1), m.group(2)
    if len(y) == 3:
        if not when or not str(when.year).startswith(y):
            return None
        y = str(when.year)
    return f"DP{y}-{n}"


def parse_cdsl(content: bytes, base_url: str = CDSL_BASE) -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for tr in tree.css("tbody#tblCommuniquDtlBody tr"):
        tds = tr.css("td")
        a = tr.css_first("a")
        if len(tds) < 4 or a is None:
            continue
        no = tds[0].text(strip=True)
        d = parse_date(tds[3].text(strip=True))
        href = absolute(base_url, a.attributes.get("href") or "")
        dept = re.sub(r"\s+", " ", tds[2].text(strip=True)) or None
        out.append(Candidate(url=href, title=re.sub(r"\s+", " ", a.text(strip=True)), issue_date=d,
                             ref_raw=cdsl_number(no, d) or no, department=dept, pdf_url=href,
                             meta={"cdsl_no": no}))
    return out


class CdslCommuniques(Adapter):
    id = "cdsl_comm"
    tier = 2
    issuer = "CDSL"
    doc_type = "communique"
    hosts = ("www.cdslindia.com",)
    entity_type = ("ALL",)
    phase = "D"
    health = HealthRule(stale_after_days=14, min_items=20)
    # Per-security and per-intermediary notices: not rule changes.
    _DROP = re.compile(
        r"^(DETAILS OF SECURITIES ADMITTED|WITHDRAWAL OF SECURITIES|DETAILS OF CHANGE OF RTA|DETAILS OF CORPORATE ACTIONS|"
        r"CHANGE OF NAME EFFECTED BY|WITHDRAWAL OF DEPOSITORY PARTICIPANT|WI+THDRAWAL OF REGI+STRAR|"
        r"REVISED SETTLEMENT SCHEDULE|EARLY REDEMPTION OF SOVEREIGN GOLD|CDSLS? DP TRAINING)", re.I)

    def listing_urls(self, since, backfill):
        # One page holds the full history (about 12,700 rows since 1999), so backfill reads it too.
        yield "all", CDSL, {}

    def parse_listing(self, content, url):
        return parse_cdsl(content)

    def keep(self, c):
        if c.department and c.department.lower() == "admission cell":
            return False
        if self._DROP.search(c.title):
            return False
        return c.issue_date is not None and c.issue_date >= BACKFILL_FROM

    def detail_url(self, c):
        return c.url

    def detail_expect(self, c):
        return "pdf"

    def ref_for(self, c, d=None):
        n = refs.normalise(c.ref_raw or "", issuer=self.issuer, when=c.issue_date) if c.ref_raw else None
        if not n:
            return super().ref_for(c, d)
        aliases = []
        if d and d.text:
            num = n.rsplit("-", 1)[-1]
            for m in _CDSL_LONG.finditer(d.text[:2000]):
                if m.group(1).lstrip("0") == num.lstrip("0"):
                    aliases.append(refs.normalise(m.group(0), issuer=self.issuer))
                    break
        return n, c.ref_raw, [a for a in aliases if a]

    def own_ref(self, norm):
        return norm.startswith("CDSL")


# ---- AMFI --------------------------------------------------------------------------------------
AMFI = "https://www.amfiindia.com/circulars"
AMFI_BASE = "https://www.amfiindia.com/"
_FLIGHT = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.S)
_TABS = {"amfiCirculars": "AMFI Best Practice Guidelines flowing from SEBI Circular",
         "otherCirculars": "Other AMFI Best Practice Guidelines"}


def _flight(content: bytes) -> str:
    s = content.decode("utf-8", "replace")
    return "".join(json.loads(c) for c in _FLIGHT.findall(s))


def amfi_ref(printed: str) -> str | None:
    """'135/ BP/ 123/ 2025-26' -> 'AMFI/135/BP/123/2025-26'; 'AMFI BP Cir/112-b/2025-26' -> 'AMFI/135/BP/112-b/2025-26'."""
    t = re.sub(r"\s+", " ", printed or "").strip()
    if not t:
        return None
    t = re.sub(r"^AMFI\s*BP\s*Cir(?:cular)?\s*(?:No\.?)?\s*/?\s*", "135/BP/", t, flags=re.I)
    t = re.sub(r"^AMFI\s*/?\s*", "", t, flags=re.I)
    t = re.sub(r"\s*/\s*", "/", t).replace(" ", "")
    if not re.search(r"/(?:19|20)\d{2}(?:-\d{2})?$", t):
        return None
    return "AMFI/" + t


def _links(desc: list) -> list[tuple[str, str]]:
    out = []
    for p in desc or []:
        for ch in p.get("children") or []:
            if ch.get("type") == "link" and ch.get("url"):
                text = "".join(x.get("text", "") for x in ch.get("children") or [])
                out.append((ch["url"], re.sub(r"\s+", " ", text).strip()))
    return out


def parse_amfi(content: bytes, base_url: str = AMFI_BASE) -> list[Candidate]:
    f = _flight(content)
    i = f.find('{"amfiCirculars"')
    if i < 0:
        return []
    obj, _ = json.JSONDecoder().raw_decode(f[i:])
    out = []
    for key, tab in _TABS.items():
        for x in obj.get(key) or []:
            links = _links(x.get("description"))
            if not links:
                continue
            url, title = links[0]
            url = absolute(base_url, url.replace(" ", "%20"))
            try:
                d = date.fromisoformat(x.get("date") or "")
            except ValueError:
                d = None
            printed = re.sub(r"\s+", " ", x.get("title") or "").strip()
            out.append(Candidate(url=url, title=title or printed, issue_date=d, ref_raw=amfi_ref(printed),
                                 pdf_url=url if url.lower().endswith(".pdf") else None,
                                 department=tab, doc_type="best_practice_guideline",
                                 meta={"amfi_id": x.get("id"), "amfi_ref_printed": printed,
                                       "attachments": [absolute(base_url, u.replace(" ", "%20")) for u, _ in links[1:]]}))
    out.sort(key=lambda c: c.issue_date or date.min, reverse=True)
    return out


class AmfiCirculars(Adapter):
    id = "amfi_circ"
    tier = 3
    issuer = "AMFI"
    doc_type = "best_practice_guideline"
    hosts = ("www.amfiindia.com",)
    entity_type = ("ALL",)
    asset_class = ("MF",)
    phase = "D"
    # Few a year (last on 12 Mar 2026 when recorded). The page lists 153 since 2003, 34 of them on or
    # after the 22 Aug 2022 floor; min_items counts kept rows and the kept set only grows.
    health = HealthRule(stale_after_days=365, min_items=20)

    def listing_urls(self, since, backfill):
        yield "all", AMFI, {}     # one page holds every circular since 2003

    def parse_listing(self, content, url):
        return parse_amfi(content)

    def keep(self, c):
        return c.issue_date is not None and c.issue_date >= BACKFILL_FROM

    def detail_url(self, c):
        return c.pdf_url

    def ref_for(self, c, d=None):
        n = refs.normalise(c.ref_raw, issuer=self.issuer) if c.ref_raw else None
        if n:
            return n, c.ref_raw, []
        return super().ref_for(c, d)

    def own_ref(self, norm):
        return norm.startswith("AMFI")


ADAPTERS = [NsdlCirculars, CdslCommuniques, AmfiCirculars]
