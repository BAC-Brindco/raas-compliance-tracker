"""C2: provisions with validity and successor. Everything starts verified = false.

Two inputs: config/provisions.yaml (known remaps), and provision citations found by code in record text
("section 11(1) of the Securities and Exchange Board of India Act, 1992"). A note points at a provision
ID. `current(id)` follows replaced_by to the provision in force, so a renumbering is one remap.
"""
from __future__ import annotations

import re
from datetime import date

import yaml

from .settings import CONFIG
from .textx import locate

ACTS = {
    "Securities and Exchange Board of India Act, 1992": "SEBIA1992",
    "Securities Contracts (Regulation) Act, 1956": "SCRA1956",
    "Depositories Act, 1996": "DA1996",
    "Foreign Exchange Management Act, 1999": "FEMA1999",
    "Income-tax Act, 1961": "ITA1961",
    "Income-tax Act, 2025": "ITA2025",
    "Prevention of Money-laundering Act, 2002": "PMLA2002",
    "Limited Liability Partnership Act, 2008": "LLPA2008",
    "Companies Act, 2013": "CA2013",
    "International Financial Services Centres Authority Act, 2019": "IFSCAA2019",
}
_ACT_RX = "|".join(re.escape(a).replace(r"\ ", r"\s+").replace(r"\-", r"[-\s]?") for a in ACTS)
CITE = re.compile(r"\b(?:section|sub-section|clause)\s+(\d+[A-Z]{0,3}(?:\s*\(\s*[0-9a-z]+\s*\))*)\s+of\s+the\s+(" + _ACT_RX + ")",
                  re.I)


def _act_key(name: str) -> str | None:
    flat = re.sub(r"[\s-]+", " ", name).lower()
    for a, k in ACTS.items():
        if re.sub(r"[\s-]+", " ", a).lower() == flat:
            return k
    return None


def provision_id(act_key: str, section: str) -> str:
    return f"{act_key}:s{re.sub(r'\s+', '', section)}"


def cited(text: str) -> list[tuple[str, str, str, str]]:
    """(provision_id, act name, section, verbatim citation) for every citation in text."""
    out = []
    for m in CITE.finditer(text or ""):
        k = _act_key(m.group(2))
        if k:
            out.append((provision_id(k, m.group(1)), m.group(2), re.sub(r"\s+", "", m.group(1)), m.group(0)))
    return out


def load_config(db) -> int:
    rows = yaml.safe_load((CONFIG / "provisions.yaml").read_text(encoding="utf-8"))["provisions"]
    n = 0
    # insert targets before rows that point at them
    for r in sorted(rows, key=lambda r: r.get("replaced_by") is not None):
        n += bool(db.one(
            "insert into provisions (provision_id, act, section, heading, valid_from, valid_to, replaced_by) "
            "values (%s,%s,%s,%s,%s,%s,%s) on conflict (provision_id) do update set heading = excluded.heading, "
            "valid_from = excluded.valid_from, valid_to = excluded.valid_to, replaced_by = excluded.replaced_by "
            "returning provision_id",
            (r["provision_id"], r["act"], r["section"], r.get("heading"), r.get("valid_from"), r.get("valid_to"),
             r.get("replaced_by"))))
    return n


def harvest(db, since_id: int = 0) -> int:
    """Store every provision cited in record text (verified = false, with the citing quote and page)."""
    n = 0
    for r in db.q("select id, ref_norm, text from records where text is not null and id > %s", (since_id,)):
        for pid, act, sec, quote in cited(r["text"]):
            n += bool(db.one(
                "insert into provisions (provision_id, act, section, source_ref, evidence_quote, evidence_page) "
                "values (%s,%s,%s,%s,%s,%s) on conflict (provision_id) do nothing returning provision_id",
                (pid, act, sec, r["ref_norm"], quote, locate(r["text"], quote))))
    return n


def verify(db, pid: str, ref: str, quote: str, reviewer: str) -> str:
    row = db.one("select text from records where ref_norm = %s", (ref,))
    if row is None or not row["text"]:
        return f"record {ref} has no stored text"
    page = locate(row["text"], quote)
    if page is None:
        return "quote not found verbatim in the record text, nothing changed"
    db.q("update provisions set verified = true, verified_by = %s, verified_at = now(), source_ref = %s, "
         "evidence_quote = %s, evidence_page = %s where provision_id = %s", (reviewer, ref, quote, page, pid))
    return f"verified {pid} on page {page} of {ref}"


def current(db, pid: str, on: date | None = None) -> dict | None:
    seen = set()
    row = db.one("select * from provisions where provision_id = %s", (pid,))
    while row and row["replaced_by"] and row["provision_id"] not in seen:
        seen.add(row["provision_id"])
        if on and row["valid_to"] and on <= row["valid_to"]:
            break
        row = db.one("select * from provisions where provision_id = %s", (row["replaced_by"],))
    return row
