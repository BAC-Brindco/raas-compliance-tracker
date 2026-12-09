"""Content-addressed byte store, keyed by SHA-256. Bytes are archived before anything parses them (rule 5).

Backends: `file` (local dev and tests), `db` (compliance.blobs, gzip), `bucket` (private Supabase
Storage bucket `compliance-docs`, the production default). All return (sha256, storage_key).
"""
from __future__ import annotations

import gzip
import hashlib
from pathlib import Path
from typing import Protocol

import httpx


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def key_for(h: str, ext: str = "") -> str:
    return f"{h[:2]}/{h}{ext}"


class Store(Protocol):
    def put(self, content: bytes) -> tuple[str, str]: ...
    def get(self, key: str) -> bytes: ...


class FileStore:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    def put(self, content: bytes) -> tuple[str, str]:
        h = sha256(content)
        key = key_for(h)
        p = self.root / key
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".part")
            tmp.write_bytes(content)
            tmp.replace(p)
        return h, key

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()


class DbStore:
    def __init__(self, db):
        self.db = db

    def put(self, content: bytes) -> tuple[str, str]:
        h = sha256(content)
        key = key_for(h)
        self.db.q("insert into blobs (storage_key, sha256, bytes, gz) values (%s, %s, %s, %s) "
                  "on conflict (storage_key) do nothing", (key, h, len(content), gzip.compress(content, 6)))
        return h, key

    def get(self, key: str) -> bytes:
        row = self.db.one("select gz from blobs where storage_key = %s", (key,))
        if row is None:
            raise KeyError(key)
        return gzip.decompress(row["gz"])


class BucketStore:
    """Supabase Storage REST. The key is a secret (COMPLIANCE_STORAGE_KEY) and is never logged."""

    def __init__(self, base_url: str, key: str, bucket: str = "compliance-docs"):
        self.base, self.bucket = base_url.rstrip("/"), bucket
        self.http = httpx.Client(timeout=60, headers={"Authorization": f"Bearer {key}", "apikey": key})
        self._seen: set[str] = set()

    def put(self, content: bytes) -> tuple[str, str]:
        h = sha256(content)
        key = key_for(h)
        if key in self._seen:
            return h, key
        r = self.http.post(f"{self.base}/storage/v1/object/{self.bucket}/{key}", content=content,
                           headers={"Content-Type": "application/octet-stream", "x-upsert": "false"})
        # 409/400 "Duplicate" means the same bytes are already stored, which is the point of hashing.
        if r.status_code not in (200, 201) and not (r.status_code in (400, 409) and "uplicate" in r.text):
            raise RuntimeError(f"storage upload failed: HTTP {r.status_code}")
        self._seen.add(key)
        return h, key

    def get(self, key: str) -> bytes:
        r = self.http.get(f"{self.base}/storage/v1/object/authenticated/{self.bucket}/{key}")
        r.raise_for_status()
        return r.content


def make_store(settings, db=None) -> Store:
    if settings.storage == "bucket":
        if not (settings.supabase_url and settings.storage_key):
            raise SystemExit("COMPLIANCE_STORAGE=bucket needs SUPABASE_URL and COMPLIANCE_STORAGE_KEY")
        return BucketStore(settings.supabase_url, settings.storage_key, settings.bucket)
    if settings.storage == "db":
        if db is None:
            raise SystemExit("COMPLIANCE_STORAGE=db needs COMPLIANCE_DSN")
        return DbStore(db)
    return FileStore(settings.storage_dir)
