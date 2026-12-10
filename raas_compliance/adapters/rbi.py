"""RBI sources the events_bot does not cover (OVERLAP_AUDIT A8, A9 backfill, A10, A11, A12, A14 withdrawn).

Host choice (build plan B4): www.rbi.org.in, not website.rbi.org.in. The legacy host still serves the
FEMA notification listing with year postbacks back to 1999, every Master Direction page with its
"Updated as on" line, and the FAQ pages, and events_bot already polls it, so one host is coordinated.
website.rbi.org.in is the named fallback if the legacy pages are retired (FLAGS F-13).

Year listings are ASP.NET pages: GET, then POST back the hidden state with hdnYear=<year>, hdnMonth=0.
Rows alternate: a date row, then item rows [title, number?, size] with links [detail page, PDF].
"""
from __future__ import annotations

import re
from datetime import date

from selectolax.parser import HTMLParser

from .base import Adapter, Candidate, Detail, HealthRule, SnapshotTarget, absolute, parse_date

WWW = "https://www.rbi.org.in/Scripts/"


def parse_year_listing(content: bytes, base_url: str) -> list[Candidate]:
    tree = HTMLParser(content.decode("utf-8", "replace"))
    out: list[Candidate] = []
    current: date | None = None
    for tr in tree.css("tr"):
        cells = tr.css("td, th")      # the date row is <th colspan=5>Dec 08, 2026
        texts = [c.text(strip=True) for c in cells]
        if len(cells) == 1 or (texts and parse_date(texts[0]) and len(cells) <= 2 and not tr.css("a")):
            d = parse_date(texts[0]) if texts else None
            if d:
                current = d
            continue
        links = [a.attributes.get("href") or "" for a in tr.css("a")]
        detail = next((h for h in links if re.search(r"\.aspx\?Id=\d+", h, re.I)), None)
        pdf = next((h for h in links if h.lower().endswith(".pdf")), None)
        if not detail and not pdf:
            continue
        title = re.sub(r"\s+", " ", texts[0]).strip() if texts else ""
        if not title:
            continue
        number = texts[1] if len(texts) >= 3 and not re.search(r"\bkb\b", texts[1], re.I) else None
        out.append(Candidate(url=absolute(base_url, detail or pdf), title=title, issue_date=current,
                             ref_raw=number or None, pdf_url=absolute(base_url, pdf) if pdf else None,
                             meta={"rbi_id": int(re.search(r"Id=(\d+)", detail, re.I).group(1)) if detail else None}))
    return out


class RbiYearListing(Adapter):
    issuer = "RBI"
    hosts = ("www.rbi.org.in", "rbidocs.rbi.org.in")
    page = ""
    first_year = 2022     # FLAGS F-01

    def listing_urls(self, since, backfill):
        url = WWW + self.page
        if not backfill:
            yield "latest", url, {}
            return
        y0 = (since or date(self.first_year, 1, 1)).year
        for y in range(y0, date.today().year + 1):
            yield str(y), url, {"aspnet": {"hdnYear": str(y), "hdnMonth": "0"}}

    def parse_listing(self, content, url):
        return parse_year_listing(content, WWW)

    def detail_url(self, c):
        return c.pdf_url or c.url

    def own_ref(self, norm):
        return norm.startswith(("FEMA", "RBI/", "RBI AP DIR"))

    def alias_ok(self, norm):
        return norm.startswith(("RBI/", "RBI AP DIR", "FEMA"))

    def ref_for(self, c, d=None):
        # A circular quotes the FEMA notification it implements ("notified vide Notification No. FEMA
        # 401/2026-RB"). That number names another document, so it is an alias only of a FEMA notification.
        n, raw, aliases = super().ref_for(c, d)
        if not n.startswith("FEMA"):
            aliases = [x for x in aliases if not x.startswith("FEMA")]
        return n, raw, aliases


class RbiFema(RbiYearListing):
    """A8: FEMA notifications (regulations and amendments). Ref: FEMA NNN(..)/YYYY-RB."""
    id = "rbi_fema"
    tier = 1
    doc_type = "fema_notification"
    page = "Bs_FemaNotifications.aspx"
    health = HealthRule(stale_after_days=120, min_items=3)

    def ref_for(self, c, d=None):
        # The listing sometimes prints the number without its year ("FEMA 23(R)"). The PDF never does.
        if c.ref_raw and not re.search(r"/\s*(?:19|20)\d{2}\s*-\s*RB", c.ref_raw, re.I):
            c = Candidate(**{**c.__dict__, "ref_raw": None})
        return super().ref_for(c, d)


class RbiNotificationsBackfill(RbiYearListing):
    """A9 history before events_bot started (1 Oct 2026). Backfill only, daily polling is events_bot's."""
    id = "rbi_notif_backfill"
    tier = 1
    doc_type = "rbi_notification"
    page = "NotificationUser.aspx"

    def listing_urls(self, since, backfill):
        if backfill:
            yield from super().listing_urls(since, backfill)


class RbiDrafts(RbiYearListing):
    """A11, Tier 2: draft notifications and guidelines open for comment."""
    id = "rbi_drafts"
    tier = 2
    doc_type = "draft_direction"
    page = "DraftNotificationsGuildelines.aspx"
    health = HealthRule(stale_after_days=120, min_items=1)


# ---- snapshots ---------------------------------------------------------------------------------------
class RbiMasterDirections(Adapter):
    """A10: hash the FEMA Master Directions daily; alert on a new "Updated as on" date or any text change."""
    id = "rbi_md"
    tier = 1
    kind = "snapshot"
    issuer = "RBI"
    doc_type = "master_direction"
    hosts = ("www.rbi.org.in",)
    entity_type = ("LLP", "LRS", "TRUST")
    health = HealthRule(max_consecutive_errors=2)
    TARGETS = [
        (12710, "FED Master Direction No.15/2024-25", "Master Direction - Overseas Investment"),
        (10192, "FED Master Direction No.7/2015-16", "Master Direction - Liberalised Remittance Scheme (LRS)"),
        (10202, "FED Master Direction No.18/2015-16", "Master Direction - Reporting under Foreign Exchange Management Act, 1999"),
    ]

    def snapshot_targets(self):
        return [SnapshotTarget(url=f"{WWW}BS_ViewMasDirections.aspx?id={i}", ref_raw=ref, title=t,
                               selector="table.td, .tablebg, #doublescroll", must_contain=ref)
                for i, ref, t in self.TARGETS]

    def own_ref(self, norm):
        return norm.startswith("RBI FED MD")

    def alias_ok(self, norm):
        return norm.startswith("RBI/")


class RbiFaqs(Adapter):
    """A12, Tier 2: forex FAQ and the Alert List of unauthorised forex platforms."""
    id = "rbi_faq"
    tier = 2
    kind = "snapshot"
    issuer = "RBI"
    doc_type = "faq"
    hosts = ("www.rbi.org.in",)
    entity_type = ("ALL", "LRS")
    health = HealthRule(max_consecutive_errors=2)

    def snapshot_targets(self):
        return [
            SnapshotTarget(url=f"{WWW}FAQView.aspx?Id=146", ref_raw=None,
                           title="RBI FAQ: Foreign Exchange (Forex) Transactions"),
            SnapshotTarget(url=f"{WWW}bs_viewcontent.aspx?Id=4235", ref_raw=None,
                           title="RBI Alert List of unauthorised forex trading platforms"),
        ]

    def ref_for(self, c, d=None):
        slug = "RBI FAQ 146" if "FAQView" in c.url else "RBI ALERT LIST"
        return slug, None, []


class RbiCircularsWithdrawn(Adapter):
    """A14 (withdrawn part), Tier 2. A long page of withdrawn circulars by subject and date.
    Each change is diffed. Supersession parsing reads the diff (graph.withdrawn_from_snapshot)."""
    id = "rbi_withdrawn"
    tier = 2
    kind = "snapshot"
    issuer = "RBI"
    doc_type = "withdrawn_list"
    hosts = ("www.rbi.org.in",)
    health = HealthRule(max_consecutive_errors=2)

    def snapshot_targets(self):
        return [SnapshotTarget(url=f"{WWW}NotificationUserWithdrawnCircular.aspx", ref_raw=None,
                               title="RBI Circulars Withdrawn")]

    def ref_for(self, c, d=None):
        return "RBI CIRCULARS WITHDRAWN", None, []


ADAPTERS = [RbiFema, RbiNotificationsBackfill, RbiDrafts, RbiMasterDirections, RbiFaqs, RbiCircularsWithdrawn]


def detail_from_page(content: bytes, base_url: str) -> Detail:
    """An RBI item page (NotificationUser.aspx?Id=N): the PDF link and the page text."""
    from ..textx import html_text
    s = content.decode("utf-8", "replace")
    m = re.search(r"href=['\"]?(https://rbidocs\.rbi\.org\.in/[^'\" >]+\.pdf)", s, re.I)
    x = html_text(content, "table.td, .tablebg")
    return Detail(text=x.text, pages=1, pdf_url=m.group(1) if m else None)
