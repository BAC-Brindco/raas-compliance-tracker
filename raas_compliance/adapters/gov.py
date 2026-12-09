"""DEA gazette notifications (A15), IFSCA (A19) and FIU-IND (A18). None is polled by another system."""
from __future__ import annotations

import re
from datetime import date

from selectolax.parser import HTMLParser

from .base import Adapter, Candidate, Detail, HealthRule, absolute, parse_date

# ---- DEA ---------------------------------------------------------------------------------------------
DEA = "https://dea.gov.in/documents-gazette-notification?sort_order=DESC&items_per_page=20"


def parse_dea(content: bytes, base_url: str = "https://dea.gov.in/") -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for row in tree.css("div.customTablebdr"):
        t = row.css_first(".documentRecordTitle")
        d = row.css_first(".docDate")
        a = row.css_first("a.viewBtn") or row.css_first("a[href$='.pdf']")
        if t is None or a is None:
            continue
        href = absolute(base_url, a.attributes.get("href") or "")
        out.append(Candidate(url=href, title=re.sub(r"\s+", " ", t.text(strip=True)),
                             issue_date=parse_date(d.text(strip=True)) if d else None, pdf_url=href))
    return out


class DeaGazette(Adapter):
    id = "dea_gazette"
    tier = 1
    issuer = "DEA"
    doc_type = "gazette_notification"
    hosts = ("dea.gov.in",)
    health = HealthRule(stale_after_days=365, min_items=5)
    # dea.gov.in refuses connections from GitHub runners (reachability run, 9 Dec 2026). DEA notifications are
    # also published in the e-Gazette under the Ministry of Finance, which the egazette adapter reads (F-06).
    fallback = "egazette"

    def listing_urls(self, since, backfill):
        yield "p0", DEA, {}
        if backfill:
            for p in range(1, 6):
                yield f"p{p}", f"{DEA}&page={p}", {}

    def parse_listing(self, content, url):
        return parse_dea(content)

    def own_ref(self, norm):
        return norm.startswith(("GSR", "SO", "CG-"))

    def alias_ok(self, norm):
        return norm.startswith(("GSR", "SO", "CG-"))


# ---- IFSCA -------------------------------------------------------------------------------------------
IFSCA = "https://ifsca.gov.in/Home/NewSection"
IFSCA_KEEP = {"Circular", "Regulation", "Notification", "Public Consultation", "Public Comments", "FAQs",
              "Informal Guidance", "Act", "Rules", "Guidelines", "Govt. Notifications", "AML Compliance",
              "Press Release"}
IFSCA_DOC = {"Circular": "circular", "Regulation": "regulation", "Notification": "notification",
             "Public Consultation": "draft_consultation", "Public Comments": "draft_consultation",
             "FAQs": "faq", "Informal Guidance": "guidance", "Act": "act", "Rules": "rules",
             "Guidelines": "guidelines", "Govt. Notifications": "gazette_notification",
             "AML Compliance": "aml", "Press Release": "press_release"}


def parse_ifsca(content: bytes) -> list[Candidate]:
    s = content.decode("utf-8", "replace")
    tree = HTMLParser(s)
    out = []
    for tr in tree.css("tr"):
        tds = tr.css("td")
        a = tr.css_first("a")
        if len(tds) < 3 or a is None:
            continue
        typ = re.sub(r"\s+", " ", tds[1].text(strip=True))
        if typ not in IFSCA_KEEP:
            continue
        m = re.search(r"(\d{2}/\d{2}/\d{4})", tds[0].text(strip=True))
        href = (a.attributes.get("href") or "").replace(" ", "+")   # base64 ids lose '+' in the markup
        out.append(Candidate(url=href, title=re.sub(r"\s+", " ", tds[2].text(strip=True)),
                             issue_date=parse_date(m.group(1)) if m else None, doc_type=IFSCA_DOC[typ],
                             meta={"ifsca_type": typ}))
    return out


def ifsca_pdf(content: bytes, base_url: str = "https://ifsca.gov.in/") -> str | None:
    s = content.decode("utf-8", "replace")
    # GetFileView is an HTML viewer around the file. ViewFile with the same query serves the PDF itself.
    m = re.search(r"""href=['"](/CommonDirect/(?:ViewFile|DownloadFile|GetFileView)\?[^'"]+)['"]""", s)
    if not m:
        return None
    path = re.sub(r"/(?:GetFileView|DownloadFile)\?", "/ViewFile?", m.group(1).replace("&amp;", "&"))
    return absolute(base_url, path)


class Ifsca(Adapter):
    id = "ifsca"
    tier = 1
    issuer = "IFSCA"
    doc_type = "circular"
    hosts = ("ifsca.gov.in",)
    entity_type = ("ALL", "GIFT")
    health = HealthRule(stale_after_days=30, min_items=50)
    since_floor = date(2022, 8, 22)

    def listing_urls(self, since, backfill):
        yield "all", IFSCA, {}     # one page holds every update since 2020

    def parse_listing(self, content, url):
        return parse_ifsca(content)

    def keep(self, c):
        return c.issue_date is None or c.issue_date >= self.since_floor

    def detail_url(self, c):
        return c.url

    def detail_expect(self, c):
        return "html"

    def parse_detail(self, content, c, content_type):
        if content[:4] == b"%PDF":
            return super().parse_detail(content, c, content_type)
        pdf = ifsca_pdf(content)
        if pdf:
            return Detail(pdf_url=pdf)
        return super().parse_detail(content, c, content_type)

    def own_ref(self, norm):
        return norm.startswith("IFSCA")


# ---- FIU-IND -----------------------------------------------------------------------------------------
FIU = "https://fiuindia.gov.in/files/"
_FIU_DATE = re.compile(r"(\d{2})(\d{2})(\d{4})\.pdf$", re.I)


def _date_from_pdf_name(href: str) -> date | None:
    m = _FIU_DATE.search(href)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def parse_fiu_table(content: bytes, base_url: str) -> list[Candidate]:
    """Downloads and What's New: rows of [title] with PDF links. Compliance orders: [S.No., Date, Description, ...]."""
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out = []
    for tr in tree.css("tr"):
        tds = tr.css("td")
        links = [a.attributes.get("href") or "" for a in tr.css("a")]
        pdfs = [h for h in links if h.lower().endswith(".pdf")]
        if not tds or not pdfs:
            continue
        texts = [re.sub(r"\s+", " ", td.text(strip=True)) for td in tds]
        if len(texts) >= 3 and re.fullmatch(r"\d+", texts[0]):
            title, d = texts[2], parse_date(texts[1])
        else:
            title = max(texts, key=len)
            d = _date_from_pdf_name(pdfs[0])
        if not title or title.lower() in ("..more", "more"):
            continue
        for p in pdfs[:1]:
            url = absolute(base_url, p)
            out.append(Candidate(url=url, title=title, issue_date=d, pdf_url=url))
    return out


class FiuInd(Adapter):
    id = "fiu_ind"
    tier = 1
    issuer = "FIU"
    doc_type = "fiu_notice"
    hosts = ("fiuindia.gov.in",)
    entity_type = ("ALL", "MEMBER")
    asset_class = ("VDA",)
    fallback = "pib"     # F-06: FIU-IND enforcement notices also appear on PIB (REUSE)
    health = HealthRule(stale_after_days=120, min_items=3)
    PAGES = [("downloads", "Downloads/Downloads.html"), ("orders", "Compliance_Orders/orders.html"),
             ("whatsnew", "misc/archive.html")]
    DROP = re.compile(r"\b(vacanc|tender|auction|e-?waste|recruit|deputation|consultant|MoU|addendum|egmont)", re.I)

    def listing_urls(self, since, backfill):
        for name, path in self.PAGES:
            yield name, FIU + path, {}

    def parse_listing(self, content, url):
        return parse_fiu_table(content, url)

    def keep(self, c):
        return not self.DROP.search(c.title + " " + (c.pdf_url or ""))

    def own_ref(self, norm):
        return norm.startswith("FIU")


ADAPTERS = [DeaGazette, Ifsca, FiuInd]
