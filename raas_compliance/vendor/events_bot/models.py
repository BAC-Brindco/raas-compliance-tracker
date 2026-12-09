"""VENDORED subset of events_bot.core.models: FetchResult only."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class FetchResult(BaseModel):
    url: str
    final_url: str
    status: int
    fetched_at: datetime
    headers: dict[str, str] = Field(default_factory=dict)
    content: bytes = b""
    not_modified: bool = False
    document_id: int | None = None
    sha256: str | None = None

    model_config = {"arbitrary_types_allowed": True}
