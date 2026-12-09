"""Adapter contract. One adapter per source, all writing the common Record (source map section G).

An adapter is two pure parsers plus URL builders, so every parser is tested on a recorded fixture
(rule 10) and the network code lives in one place (ingest.py):

    listing_urls(since, backfill)   -> [(chunk_key, url, extra_kwargs)]   which pages to read
    parse_listing(content, url)     -> [Candidate]                        pure, fixture-tested
    detail_url(candidate)           -> url | None                         page or PDF to fetch per new item
    parse_detail(content, cand, ct) -> Detail                             pure, fixture-tested

Snapshot sources (pages that change without a new circular) implement `snapshot_targets()` and
`updated_as_on(text)` instead. Every adapter declares a HealthRule.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import ClassVar, Iterable

from .. import refs
from ..records import Record


@dataclass
class HealthRule:
    max_consecutive_errors: int = 3
    stale_after_days: int | None = None     # no new record for this long raises an alert
    min_items: int = 1                      # a listing page that parses to fewer rows is layout drift


@dataclass
class Candidate:
    url: str
    title: str
    issue_date: date | None = None
    ref_raw: str | None = None
    pdf_url: str | None = None
    department: str | None = None
    doc_type: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Detail:
    text: str | None = None
    pages: int | None = None
    pdf_url: str | None = None              # a detail page may point at the PDF (fetched next)
    ref_raw: str | None = None
    effective_date: date | None = None
    comment_deadline: date | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class SnapshotTarget:
    url: str
    ref_raw: str | None
    title: str
    expect: str = "html"
    selector: str | None = None
    must_contain: str | None = None   # the page is the wrong one (moved id, error page) unless this is on it


class Adapter:
    id: ClassVar[str]
    tier: ClassVar[int]
    issuer: ClassVar[str]
    doc_type: ClassVar[str]
    kind: ClassVar[str] = "register"                # register | snapshot
    hosts: ClassVar[tuple[str, ...]] = ()
    entity_type: ClassVar[tuple[str, ...]] = ("ALL",)
    asset_class: ClassVar[tuple[str, ...]] = ()
    health: ClassVar[HealthRule] = HealthRule()
    listing_expect: ClassVar[str] = "html"
    phase: ClassVar[str] = "B"
    fallback: ClassVar[str | None] = None           # source id used when this one is unreachable (F-06)

    # ---- register sources ----------------------------------------------------------------------
    def listing_urls(self, since: date | None, backfill: bool) -> Iterable[tuple[str, str, dict]]:
        raise NotImplementedError

    def parse_listing(self, content: bytes, url: str) -> list[Candidate]:
        raise NotImplementedError

    def detail_url(self, c: Candidate) -> str | None:
        return c.pdf_url or c.url

    def detail_headers(self, c: Candidate) -> dict | None:
        """Extra request headers for the detail and PDF fetch (MCA needs its e-book page as Referer)."""
        return None

    def detail_expect(self, c: Candidate) -> str:
        u = (self.detail_url(c) or "").lower()
        return "pdf" if u.endswith(".pdf") or c.pdf_url else "html"

    def parse_detail(self, content: bytes, c: Candidate, content_type: str | None) -> Detail:
        from ..textx import html_text, pdf_text
        if content[:4] == b"%PDF":
            x = pdf_text(content)
            blank = sum(1 for p in x.text.split("\f") if not p.strip())
            if blank == x.pages:
                # Scanned images only. No text is stored: OCR output would not be verbatim (rule 3, FLAGS F-16).
                return Detail(text=None, pages=x.pages, meta={"no_text_layer": True})
            return Detail(text=x.text, pages=x.pages, meta={"pages_without_text": blank} if blank else {})
        x = html_text(content)
        return Detail(text=x.text, pages=1)

    def keep(self, c: Candidate) -> bool:
        """Filter at ingest (keyword-filtered sources override this)."""
        return True

    # ---- snapshot sources ----------------------------------------------------------------------
    def snapshot_targets(self) -> list[SnapshotTarget]:
        return []

    def updated_as_on(self, text: str) -> date | None:
        return find_updated_as_on(text)

    # ---- record building -------------------------------------------------------------------------
    def ref_for(self, c: Candidate, d: Detail | None = None) -> tuple[str, str | None, list[str]]:
        """(ref_norm, ref_raw, aliases). Printed ref first, then the first ref found in the text,
        then the numberless key."""
        aliases: list[str] = []
        for raw in (c.ref_raw, d.ref_raw if d else None):
            if raw:
                n = refs.normalise(raw, issuer=self.issuer, when=c.issue_date)
                if n:
                    return n, raw, aliases
        for f in refs.find_refs(c.title, issuer=self.issuer, when=c.issue_date):
            if self.own_ref(f.norm):
                return f.norm, f.raw, aliases
        if d and d.text:
            head = d.text[:3000]
            found = [f for f in refs.find_refs(head, issuer=self.issuer, when=c.issue_date)
                     if self.own_ref(f.norm)]
            if found:
                return found[0].norm, found[0].raw, [f.norm for f in found[1:3] if self.alias_ok(f.norm)]
        return refs.noref_key(self.id, c.issue_date, c.title), c.ref_raw, aliases

    def own_ref(self, norm: str) -> bool:
        """Does a ref found in the document's opening text name this document (not one it cites)?"""
        return True

    def alias_ok(self, norm: str) -> bool:
        return False

    def build(self, c: Candidate, d: Detail | None, pdf_sha: str | None, storage_key: str | None) -> Record:
        ref_norm, ref_raw, aliases = self.ref_for(c, d)
        return Record(
            source=self.id, ref_norm=ref_norm, ref_raw=ref_raw, aliases=aliases,
            doc_type=c.doc_type or self.doc_type, title=re.sub(r"\s+", " ", c.title).strip(), url=c.url,
            tier=self.tier, issue_date=c.issue_date, effective_date=d.effective_date if d else None,
            pdf_url=(d.pdf_url if d and d.pdf_url else c.pdf_url), pdf_sha256=pdf_sha, storage_key=storage_key,
            department=c.department, status="draft" if (c.doc_type or self.doc_type).startswith("draft") else "in_force",
            asset_class=list(self.asset_class), entity_type=list(self.entity_type),
            comment_deadline=(d.comment_deadline or (find_comment_deadline(d.text)
                                                      if (c.doc_type or self.doc_type).startswith("draft") else None))
                             if d else None,
            text=d.text if d else None,
            page_count=d.pages if d else None,
            meta={**c.meta, **(d.meta if d else {}), "issuer": self.issuer})


# ---- shared parsing helpers -------------------------------------------------------------------------
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def parse_date(s: str | None) -> date | None:
    """'Dec 08, 2026', '08 Dec 2026', '08-12-2026', '08/12/2026', '2026-12-08', 'December 8, 2026'."""
    if not s:
        return None
    t = re.sub(r"\s+", " ", s.strip().replace(",", ", ")).replace(" ,", ",")
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", t)
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d",
                "%d.%m.%Y", "%d-%b-%Y", "%d %b, %Y", "%d %B, %Y", "%b. %d, %Y", "%m/%d/%Y",
                "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(re.sub(r"\s+", " ", t.replace(",  ", ", ")).strip(), fmt).date()
        except ValueError:
            continue
    return None


_UPD = re.compile(r"\b(?:Updated\s+(?:as\s+)?on|Last\s+updated\s+on|as\s+on|updated\s+up\s*to)\s*[:\-]?\s*"
                  r"(\w+\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+\w+,?\s+\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                  re.I)


def find_updated_as_on(text: str) -> date | None:
    for m in _UPD.finditer(text or ""):
        d = parse_date(m.group(1))
        if d:
            return d
    return None


_DEADLINE = re.compile(r"comments?[^.]{0,160}?\b(?:on\s+or\s+before|latest\s+by|not\s+later\s+than|by|till|until|before)\s+"
                       r"(\w+\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+\w+,?\s+\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                       re.I | re.S)


def find_comment_deadline(text: str) -> date | None:
    """Comment deadline printed in a consultation paper or draft ('comments ... on or before 7 January 2027')."""
    for m in _DEADLINE.finditer((text or "")[:15000]):
        d = parse_date(m.group(1))
        if d:
            return d
    return None


def absolute(base: str, href: str) -> str:
    from urllib.parse import urljoin
    return urljoin(base, href.strip())
