"""C3 entities and C5 the pre-trade matrix: "is this entity allowed to hold this instrument?" with a citation.

A cell comes from the first rule in config/matrix_rules.yaml whose entity type and asset class match AND
whose every anchor is found verbatim in the cited record's stored text. The basis quote is the anchor as
printed in the source, with its page. If an anchor is missing (record not loaded, wording changed, record
superseded) the cell is "unknown" and says why. Cells are draft until reviewed. A reviewed cell is kept
as long as its inputs (rule, citations and quotes) do not change.
"""
from __future__ import annotations

import re

import yaml

from .house import house_text
from .settings import CONFIG
from .textx import locate


def load_entities(db) -> int:
    ents = yaml.safe_load((CONFIG / "entities.yaml").read_text(encoding="utf-8"))["entities"]
    from psycopg.types.json import Jsonb
    for e in ents:
        db.q("insert into entities (entity_id, entity_type, label, is_member, member_confirmed, offshore_route, "
             "net_worth_inr, net_worth_as_of, limits) values (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
             "on conflict (entity_id) do update set entity_type = excluded.entity_type, label = excluded.label, "
             "is_member = excluded.is_member, member_confirmed = excluded.member_confirmed, "
             "offshore_route = excluded.offshore_route, net_worth_inr = excluded.net_worth_inr, "
             "net_worth_as_of = excluded.net_worth_as_of, limits = excluded.limits, updated_at = now()",
             (e["entity_id"], e["entity_type"], e["label"], e.get("is_member"), e.get("member_confirmed", False),
              e.get("offshore_route"), e.get("net_worth_inr"), e.get("net_worth_as_of"), Jsonb(e.get("limits") or {})))
    return len(ents)


def load_instruments(db) -> int:
    ins = yaml.safe_load((CONFIG / "instruments.yaml").read_text(encoding="utf-8"))["instruments"]
    from psycopg.types.json import Jsonb
    for i in ins:
        db.q("insert into instruments (instrument_id, label, asset_class, venue, origin, meta) values (%s,%s,%s,%s,%s,%s) "
             "on conflict (instrument_id) do update set label = excluded.label, asset_class = excluded.asset_class, "
             "venue = excluded.venue, origin = excluded.origin, meta = excluded.meta",
             (i["id"], i["label"], i["asset_class"], i.get("venue"), i["origin"],
              Jsonb({"confirmed": i.get("confirmed", True)})))
    return len(ins)


def rules() -> list[dict]:
    return yaml.safe_load((CONFIG / "matrix_rules.yaml").read_text(encoding="utf-8"))["rules"]


def find_anchor(text: str, anchor: str) -> tuple[str, int] | None:
    """The anchor as printed in the source (whitespace may differ) and its page."""
    pattern = r"\s+".join(re.escape(w) for w in anchor.split())
    m = re.search(pattern, text or "")
    if not m:
        return None
    return m.group(0), locate(text, m.group(0)) or 1


def evaluate_cell(entity: dict, inst: dict, rule_list: list[dict], record_text) -> dict:
    """record_text(ref) -> (text, status) or None. Pure apart from that lookup, so it is unit-testable."""
    for r in rule_list:
        if entity["entity_type"] not in r["entity_types"] or inst["asset_class"] not in r["asset_classes"]:
            continue
        quotes, pages, cites, missing = [], [], [], []
        for c in r["cite"]:
            got = record_text(c["ref"])
            if got is None:
                missing.append(f"{c['ref']} not loaded")
                continue
            text, status = got
            if status in ("superseded", "withdrawn"):
                missing.append(f"{c['ref']} is {status}")
                continue
            hit = find_anchor(text, c["anchor"])
            if hit is None:
                missing.append(f"anchor not found in {c['ref']}")
                continue
            quotes.append(hit[0])
            pages.append(hit[1])
            cites.append(c["ref"])
        if missing:
            return {"verdict": "unknown", "conditions": house_text(f"Rule {r['id']} could not be checked: "
                                                                   + ", ".join(missing) + "."),
                    "citations": sorted(set(c["ref"] for c in r["cite"])), "basis_quote": None, "basis_page": None,
                    "rule_id": r["id"]}
        cond = house_text(" ".join(r["conditions"].split()))
        if entity.get("is_member") and not entity.get("member_confirmed") and "MEMBER" in r.get("entity_types", []):
            cond += " Assumes exchange membership, not yet confirmed (F-02)."
        return {"verdict": r["verdict"], "conditions": cond, "citations": sorted(set(cites)),
                "basis_quote": "\n".join(quotes), "basis_page": pages[0], "rule_id": r["id"]}
    reason = "No reviewed rule covers this pair yet."
    if entity["entity_type"] == "TRUST" and not entity.get("offshore_route"):
        reason = "No rule yet, and the trust's offshore route is not settled (F-02)."
    return {"verdict": "unknown", "conditions": reason, "citations": [], "basis_quote": None, "basis_page": None,
            "rule_id": None}


def compute(db) -> dict:
    ents = db.q("select * from entities order by entity_id")
    ins = db.q("select * from instruments order by instrument_id")
    rl = rules()
    cache: dict[str, tuple[str, str] | None] = {}

    def record_text(ref: str):
        if ref not in cache:
            row = db.one("select text, status from records where ref_norm = %s or %s = any(aliases) limit 1", (ref, ref))
            cache[ref] = (row["text"], row["status"]) if row and row["text"] else None
        return cache[ref]

    counts = {"cells": 0, "changed": 0}
    for e in ents:
        for i in ins:
            cell = evaluate_cell(e, i, rl, record_text)
            prev = db.one("select verdict, conditions, citations, basis_quote, rule_id, status from matrix "
                          "where entity_id = %s and instrument_id = %s", (e["entity_id"], i["instrument_id"]))
            same = prev is not None and all(prev[k] == cell[k] for k in ("verdict", "conditions", "citations",
                                                                          "basis_quote", "rule_id"))
            counts["cells"] += 1
            if same:
                continue
            counts["changed"] += 1
            db.q("insert into matrix (entity_id, instrument_id, verdict, conditions, citations, basis_quote, basis_page, "
                 "rule_id, status) values (%s,%s,%s,%s,%s,%s,%s,%s,'draft') on conflict (entity_id, instrument_id) do "
                 "update set verdict = excluded.verdict, conditions = excluded.conditions, citations = excluded.citations, "
                 "basis_quote = excluded.basis_quote, basis_page = excluded.basis_page, rule_id = excluded.rule_id, "
                 "status = 'draft', reviewed_by = null, reviewed_at = null, computed_at = now()",
                 (e["entity_id"], i["instrument_id"], cell["verdict"], cell["conditions"], cell["citations"],
                  cell["basis_quote"], cell["basis_page"], cell["rule_id"]))
    return counts
