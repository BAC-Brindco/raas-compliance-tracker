"""Postgres access to schema `compliance`. Never touches another schema except the events_bot_share views (read only)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .records import Record

RECORD_COLS = ("source", "ref_raw", "ref_norm", "aliases", "doc_type", "issue_date", "effective_date", "title",
               "url", "pdf_url", "pdf_sha256", "storage_key", "department", "status", "asset_class",
               "entity_type", "comment_deadline", "text", "page_count", "events_bot_item_id", "tier", "meta")
# On a re-fetch these may improve (a PDF arrives, a date is parsed). Status and first_seen_at never change here.
REFRESH_COLS = ("ref_raw", "aliases", "effective_date", "pdf_url", "pdf_sha256", "storage_key", "department",
                "asset_class", "entity_type", "comment_deadline", "text", "page_count", "events_bot_item_id", "meta")


class Database:
    def __init__(self, dsn: str):
        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row,
                                    options="-c search_path=compliance,public -c statement_timeout=120000")

    # ---- generic ------------------------------------------------------------------------------
    def q(self, sql: str, args: Iterable[Any] | dict | None = None) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall() if cur.description else []

    def one(self, sql: str, args: Iterable[Any] | dict | None = None) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def close(self) -> None:
        self.conn.close()

    def migrate(self, folder: Path) -> list[str]:
        applied = []
        have = set()
        if self.one("select to_regclass('compliance.schema_migrations') as t")["t"]:
            have = {r["version"] for r in self.q("select version from compliance.schema_migrations")}
        for f in sorted(folder.glob("*.sql")):
            v = f.name.split("_", 1)[0]
            if v in have:
                continue
            try:
                self.conn.execute(f.read_text(encoding="utf-8"))
            except psycopg.errors.InsufficientPrivilege as e:
                raise SystemExit(f"{f.name} is not applied and this login cannot apply it ({e.diag.message_primary}). "
                                 "Migrations are applied by the database owner.") from None
            applied.append(f.name)
        return applied

    # ---- http cache (conditional GET), used by the vendored Fetcher ------------------------------
    def get_validators(self, url: str) -> dict | None:
        return self.one("select etag, last_modified from http_cache where url = %s", (url,))

    def set_validators(self, url: str, etag: str | None, last_modified: str | None) -> None:
        self.q("insert into http_cache (url, etag, last_modified) values (%s, %s, %s) "
               "on conflict (url) do update set etag = excluded.etag, last_modified = excluded.last_modified, "
               "updated_at = now()", (url, etag, last_modified))

    def insert_document(self, **_: Any) -> tuple[None, bool]:
        return None, False   # the tracker records bytes on records/snapshots, not a documents table

    # ---- records --------------------------------------------------------------------------------
    def find_ref(self, ref: str) -> dict | None:
        return self.one("select id, ref_norm, status, pdf_sha256, (text is not null or (pdf_sha256 is not null and meta->>'no_text_layer' = 'true')) as has_text from records "
                        "where ref_norm = %s or %s = any(aliases) order by ref_norm = %s desc limit 1",
                        (ref, ref, ref))

    def upsert_record(self, r: Record) -> tuple[int, bool]:
        """Insert, or refresh an existing row with the same ref_norm (or alias). Returns (id, is_new)."""
        existing = self.find_ref(r.ref_norm)
        if existing is None:
            for a in r.aliases:
                existing = self.find_ref(a)
                if existing:
                    break
        vals = r.db_values()
        if existing is None:
            cols = ", ".join(RECORD_COLS)
            ph = ", ".join(f"%({c})s" for c in RECORD_COLS)
            row = self.one(f"insert into records ({cols}) values ({ph}) "
                           f"on conflict (ref_norm) do nothing returning id", vals)
            if row is not None:
                return row["id"], True
            existing = self.find_ref(r.ref_norm)
        sets = ", ".join(f"{c} = coalesce(%({c})s, {c})" for c in REFRESH_COLS if c not in ("aliases", "meta"))
        self.q(f"update records set {sets}, "
               "aliases = (select array(select distinct unnest(aliases || %(aliases)s::text[]))), "
               "meta = meta || %(meta)s, updated_at = now() where id = %(id)s", {**vals, "id": existing["id"]})
        return existing["id"], False

    def set_status(self, ref_norm: str, status: str) -> None:
        self.q("update records set status = %s, updated_at = now() where ref_norm = %s and status <> %s",
               (status, ref_norm, status))

    # ---- snapshots --------------------------------------------------------------------------------
    def last_snapshot(self, url: str) -> dict | None:
        return self.one("select sha256, updated_as_on, text from snapshots where url = %s "
                        "order by fetched_at desc limit 1", (url,))

    def insert_snapshot(self, **kw: Any) -> int:
        return self.one("insert into snapshots (source, url, sha256, updated_as_on, prev_sha256, changed, diff, "
                        "text, storage_key) values (%(source)s, %(url)s, %(sha256)s, %(updated_as_on)s, "
                        "%(prev_sha256)s, %(changed)s, %(diff)s, %(text)s, %(storage_key)s) returning id", kw)["id"]

    # ---- links --------------------------------------------------------------------------------
    def add_link(self, from_ref: str, to_ref: str, relation: str, quote: str, page: int | None,
                 method: str) -> bool:
        row = self.one("insert into links (from_ref, to_ref, relation, evidence_quote, evidence_page, method) "
                       "values (%s, %s, %s, %s, %s, %s) on conflict (from_ref, to_ref, relation) do nothing "
                       "returning id", (from_ref, to_ref, relation, quote, page, method))
        return row is not None

    # ---- health ---------------------------------------------------------------------------------
    def health_ok(self, source: str, count: int, new: int) -> None:
        self.q("insert into source_health (source, last_run_at, last_success_at, last_new_record_at, "
               "consecutive_errors, last_error, last_count) values (%s, now(), now(), "
               "case when %s > 0 then now() end, 0, null, %s) on conflict (source) do update set "
               "last_run_at = now(), last_success_at = now(), consecutive_errors = 0, last_error = null, "
               "last_count = excluded.last_count, last_new_record_at = coalesce(excluded.last_new_record_at, "
               "source_health.last_new_record_at)", (source, new, count))

    def health_error(self, source: str, error: str) -> None:
        self.q("insert into source_health (source, last_run_at, consecutive_errors, last_error) "
               "values (%s, now(), 1, %s) on conflict (source) do update set last_run_at = now(), "
               "consecutive_errors = source_health.consecutive_errors + 1, last_error = excluded.last_error",
               (source, error[:500]))

    def raise_alert(self, source: str | None, rule: str, detail: str) -> bool:
        row = self.one("insert into health_alerts (source, rule, detail) values (%s, %s, %s) "
                       "on conflict (coalesce(source, ''), rule) where cleared_at is null do nothing returning id",
                       (source, rule, detail))
        return row is not None

    def clear_alerts(self, active: set[tuple[str, str]]) -> int:
        n = 0
        for a in self.q("select id, coalesce(source, '') as source, rule from health_alerts where cleared_at is null"):
            if (a["source"], a["rule"]) not in active:
                self.q("update health_alerts set cleared_at = now() where id = %s", (a["id"],))
                n += 1
        return n

    # ---- sends (idempotent delivery) ---------------------------------------------------------------
    def claim_send(self, kind: str, ref: str, dry_run: bool) -> bool:
        row = self.one("insert into sends (kind, ref, status) values (%s, %s, %s) on conflict (kind, ref) "
                       "do nothing returning id", (kind, ref, "dry_run" if dry_run else "claimed"))
        return row is not None

    def finish_send(self, kind: str, ref: str, error: str | None = None) -> None:
        self.q("update sends set status = %s, sent_at = now(), error = %s where kind = %s and ref = %s",
               ("failed" if error else "sent", error, kind, ref))

    # ---- backfill -----------------------------------------------------------------------------
    def chunk_done(self, source: str, chunk: str) -> bool:
        return self.one("select 1 as x from backfill_state where source = %s and chunk = %s and status = 'done'",
                        (source, chunk)) is not None

    def mark_chunk(self, source: str, chunk: str, status: str, records: int, error: str | None = None) -> None:
        self.q("insert into backfill_state (source, chunk, status, records, error) values (%s, %s, %s, %s, %s) "
               "on conflict (source, chunk) do update set status = excluded.status, records = excluded.records, "
               "error = excluded.error, done_at = now()", (source, chunk, status, records, error))


def jsonb(v: Any) -> Jsonb:
    return Jsonb(v)


def as_dt(v: Any) -> datetime | None:
    return v if isinstance(v, datetime) else None
