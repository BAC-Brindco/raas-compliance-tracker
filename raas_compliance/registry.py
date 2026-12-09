"""All adapters, and which are switched on (config/sources.yaml)."""
from __future__ import annotations

import importlib
from functools import lru_cache

import yaml

from .adapters.base import Adapter
from .settings import CONFIG

MODULES = ["sebi", "rbi", "gov", "exchanges", "depositories", "offshore", "browser_sources", "ed"]


@lru_cache
def all_adapters() -> dict[str, Adapter]:
    out: dict[str, Adapter] = {}
    for m in MODULES:
        try:
            mod = importlib.import_module(f"raas_compliance.adapters.{m}")
        except ModuleNotFoundError as e:
            if e.name == f"raas_compliance.adapters.{m}":
                continue
            raise
        for cls in getattr(mod, "ADAPTERS", []):
            a = cls()
            if a.id in out:
                raise ValueError(f"duplicate adapter id {a.id}")
            out[a.id] = a
    return out


@lru_cache
def config() -> dict:
    return yaml.safe_load((CONFIG / "sources.yaml").read_text(encoding="utf-8")) or {}


def enabled(tier: int | None = None, ids: list[str] | None = None) -> list[Adapter]:
    cfg = config().get("sources", {})
    out = []
    for aid, a in all_adapters().items():
        if ids and aid not in ids:
            continue
        c = cfg.get(aid, {})
        if not c.get("enabled", False) and not ids:
            continue
        if tier is not None and a.tier != tier:
            continue
        out.append(a)
    return out
