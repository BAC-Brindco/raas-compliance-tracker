"""The common record every adapter produces (source map section G)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from psycopg.types.json import Jsonb

STATUSES = ("in_force", "amended", "superseded", "withdrawn", "draft")


@dataclass
class Record:
    source: str
    ref_norm: str
    doc_type: str
    title: str
    url: str
    tier: int
    ref_raw: str | None = None
    aliases: list[str] = field(default_factory=list)
    issue_date: date | None = None
    effective_date: date | None = None
    pdf_url: str | None = None
    pdf_sha256: str | None = None
    storage_key: str | None = None
    department: str | None = None
    status: str = "in_force"
    asset_class: list[str] = field(default_factory=list)
    entity_type: list[str] = field(default_factory=list)
    comment_deadline: date | None = None
    text: str | None = None
    page_count: int | None = None
    events_bot_item_id: int | None = None
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"bad status {self.status!r}")
        if not self.ref_norm:
            raise ValueError("ref_norm is required (use refs.noref_key for numberless items)")
        self.aliases = sorted({a for a in self.aliases if a and a != self.ref_norm})

    def db_values(self) -> dict:
        d = asdict(self)
        d["meta"] = Jsonb(self.meta)
        return d
