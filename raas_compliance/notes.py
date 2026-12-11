"""C4: notes in five parts, per record and per entity type it applies to.

    says        verbatim passages chosen by code, with page numbers           (code, not interpretation)
    means       what it means for RAAS, per entity type                       INTERPRETATION, draft
    action      what to do, per entity, blocked when entity facts are null    INTERPRETATION, draft
    citation    ref no., URL, PDF SHA-256, pages                              (code)
    supersedes  what this record replaces, from effective links               (code)

The model (local llama-server only, rule 4) writes `means` and `action`. Its answer is cached by task,
model and input hash, then: house rules applied (rule 9), every quote must be a verbatim substring of the
record text and every figure must appear in it (rule 3, the vendored number guard). A sentence that fails
the guard is dropped. Nothing interpretive is ever reviewed automatically.
"""
from __future__ import annotations

import hashlib
import re
import sys
import time
from decimal import Decimal

from .graph import _sentences
from .house import house_text
from .textx import page_of
from .vendor.events_bot.base import Extraction, parse_number
from .vendor.events_bot.guard import _TOKEN, NumberGuard

RELEVANCE = re.compile(r"\b(overseas|OPI|ODI|LRS|liberalised remittance|limited liability partnership|LLP|trust|"
                       r"virtual digital asset|VDA|crypto|foreign portfolio|FPI|alternative investment fund|AIF|"
                       r"portfolio manager|PMS|stock broker|trading member|family office|family investment fund|"
                       r"authorised person|forex|foreign exchange|margin|position limit|insider|KYC|beneficial owner|"
                       r"income-tax|TDS|TCS|capital gains|Schedule FA|GIFT|IFSC)\b", re.I)
OPERATIVE = re.compile(r"\b(shall|is required|are required|must|not permitted|prohibited|permitted|may\s+(?:invest|make|"
                       r"remit|undertake)|with effect from|w\.e\.f\.|comes? into force|effective from|deadline|on or before|"
                       r"not allowed|limit)\b", re.I)


# Sources whose text is never given to the model (FLAGS F-20).
NO_MODEL_SOURCES = {"cdsl_comm"}


# ---- says (code) ---------------------------------------------------------------------------------------
def says_passages(text: str, n: int = 3, limit: int = 600) -> list[tuple[str, int]]:
    """Up to n verbatim passages (with page) that state the rule, scored by operative verbs and RAAS terms.
    The subject line comes first when the document has one."""
    out: list[tuple[str, int]] = []
    m = re.search(r"(?im)^\s*(?:Sub(?:ject)?\s*:\s*)(.{10,300})$", text or "")
    if m:
        out.append((m.group(0).strip(), page_of(text, m.start())))
    scored = []
    for a, b in _sentences(text or ""):
        s = text[a:b].strip()
        if len(s) < 60 or len(s) > limit:
            continue
        score = 2 * len(OPERATIVE.findall(s)) + 3 * len(RELEVANCE.findall(s))
        if score:
            scored.append((score, a, s))
    for _, a, s in sorted(scored, key=lambda x: (-x[0], x[1]))[: n - len(out)]:
        out.append((s, page_of(text, a)))
    return out


def relevant(text: str, title: str) -> bool:
    return bool(RELEVANCE.search(title or "")) or len(RELEVANCE.findall((text or "")[:20000])) >= 3


# ---- figure guard (reuses the events_bot NumberGuard) ---------------------------------------------------
def source_guard(text: str) -> NumberGuard:
    """Every number printed in the source becomes a validated extraction, so the guard accepts a figure
    only if the source prints it (same value and precision). Years, fiscal years and quarters likewise."""
    exs: list[Extraction] = []
    periods = []
    for m in _TOKEN.finditer(text or ""):
        if m.group("num"):
            v = parse_number(m.group("num"))
            if v is not None:
                exs.append(Extraction(field="src", value_text=m.group("num"), value_norm=Decimal(v), validated=True))
        else:
            periods.append(m.group(0))
    exs.append(Extraction(field="periods " + " ".join(periods), value_text="", validated=True))
    return NumberGuard(current=exs, prior=exs, source_texts=[text or ""])


def guard_text(guard: NumberGuard, s: str) -> tuple[str, list[str]]:
    """Keep sentences whose figures and quotes are all backed by the source. Returns (text, dropped reasons)."""
    kept, dropped = [], []
    for sent in re.split(r"(?<=[.!?])\s+", s.strip()):
        if not sent:
            continue
        why = guard.check_text(sent)
        if why is None:
            kept.append(sent)
        else:
            dropped.append(f"{why}: {sent[:80]}")
    return " ".join(kept), dropped


# ---- model -----------------------------------------------------------------------------------------
SYSTEM = (
    "You write short compliance notes for a single-family office in India. You are given verbatim passages "
    "from one regulatory document and one entity type. Write two fields. means: what the passages mean for "
    "that entity type, at most three sentences. action: what that entity should do, at most two sentences, "
    "or 'No action' if none. Rules: use only the passages. Do not add any number, date, percentage or amount "
    "that is not printed in the passages. Do not use dashes or semicolons. Plain sentences. If the passages "
    "do not apply to the entity type, say so in means and write 'No action'."
)
SCHEMA = {"type": "object", "properties": {"means": {"type": "string", "maxLength": 700},
                                           "action": {"type": "string", "maxLength": 400}},
          "required": ["means", "action"]}
ENTITY_TEXT = {"LLP": "a limited liability partnership resident in India that invests through OPI",
               "TRUST": "a private trust resident in India (offshore route not settled)",
               "LRS": "a resident individual investing abroad under the Liberalised Remittance Scheme",
               "GIFT": "a fund vehicle in GIFT City IFSC (not yet set up)",
               "MEMBER": "an exchange trading member", "ALL": "any RAAS entity"}


def entity_facts_block(entity_type: str, ents: list[dict]) -> str | None:
    """Why the action line is blocked for this entity type, or None if facts suffice (F-02)."""
    mine = [e for e in ents if e["entity_type"] == entity_type]
    if entity_type == "TRUST" and any(e.get("offshore_route") is None for e in mine):
        return "Action pending entity facts: the trusts' offshore route is not settled (F-02)."
    return None


def build_for_record(db, llm, rec: dict, ents: list[dict]) -> dict:
    """Write the five parts for one record. Returns counts."""
    text = rec["text"] or ""
    counts = {"parts": 0, "dropped_sentences": 0}
    version = (db.one("select coalesce(max(version), 0) as v from notes where ref_norm = %s", (rec["ref_norm"],))["v"] or 0) + 1

    def put(part, body, page=None, interp=False, entity=None, model=None, sha=None):
        db.q("insert into notes (ref_norm, entity_id, part, body, quote_page, is_interpretation, model, input_sha, version) "
             "values (%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing",
             (rec["ref_norm"], entity, part, body, page, interp, model, sha, version))
        counts["parts"] += 1

    passages = says_passages(text)
    for q, p in passages:
        put("says", q, p)
    pages = f", {rec['page_count']} pages" if rec.get("page_count") else ""
    put("citation", house_text(f"{rec['ref_norm']}. {rec['title']}. {rec['url']}"
                               + (f" PDF SHA-256 {rec['pdf_sha256']}" if rec.get("pdf_sha256") else "") + pages))
    sup = db.one("select supersedes from supersedes where ref_norm = %s", (rec["ref_norm"],))
    if sup:
        put("supersedes", house_text("Supersedes or withdraws: " + ", ".join(sup["supersedes"]) + "."))
    if llm is None or not passages or rec.get("source") in NO_MODEL_SOURCES:
        return counts
    guard = source_guard(text)
    joined = "\n\n".join(f"[page {p}] {q}" for q, p in passages)
    for et in [t for t in (rec.get("entity_type") or ["ALL"]) if t in ENTITY_TEXT]:
        user = f"Document: {rec['title']} ({rec['ref_norm']})\nEntity type: {ENTITY_TEXT[et]}\n\nPassages:\n{joined}"
        sha = hashlib.sha256(user.encode()).hexdigest()
        # The schema allows 700 + 400 characters, about 300 tokens of text plus JSON. 320 cut answers off
        # mid string, and llama-server then returned empty content (notes run of 11 Dec 2026).
        ans = llm.ask("note_means_action", SYSTEM, user, SCHEMA, max_tokens=640)
        means, d1 = guard_text(guard, house_text(ans.get("means", "")))
        action, d2 = guard_text(guard, house_text(ans.get("action", "")))
        counts["dropped_sentences"] += len(d1) + len(d2)
        blocked = entity_facts_block(et, ents)
        if means:
            put("means", means, interp=True, entity=et, model=llm.cfg.model, sha=sha)
        put("action", blocked or action or "No action stated.", interp=True, entity=et, model=llm.cfg.model, sha=sha)
    return counts


def pending_records(db, limit: int) -> list[dict]:
    """Records that need notes: seeds first, then Tier 1 relevant records, newest first."""
    rows = db.q("select id, source, ref_norm, title, url, text, pdf_sha256, page_count, entity_type, tier, meta from records r "
                "where text is not null and status in ('in_force','amended','draft') "
                "and not exists (select 1 from notes n where n.ref_norm = r.ref_norm) "
                "order by (meta ? 'seed') desc, tier, issue_date desc nulls last limit %s", (limit * 5,))
    return [r for r in rows if (r["meta"] or {}).get("seed") or relevant(r["text"], r["title"])][:limit]


MAX_CONSECUTIVE_MODEL_FAILURES = 3


def build(db, llm, limit: int = 30, budget_minutes: float = 0) -> dict:
    """Notes for up to `limit` pending records.

    A model failure on one record does not stop the run: that record's parts are removed again, so it
    stays pending and is retried next run (answers already given are in llm_cache, so the retry is cheap).
    Three failures in a row mean the model itself is down, and the run stops. `budget_minutes` stops
    before the job timeout, leaving the rest for the next run.
    """
    from .vendor.events_bot.llm_client import LLMUnavailable
    ents = db.q("select * from entities")
    total = {"records": 0, "parts": 0, "dropped_sentences": 0, "model_failures": 0, "deferred": 0}
    deadline = time.monotonic() + 60 * budget_minutes if budget_minutes else None
    streak = 0
    pending = pending_records(db, limit)
    for i, rec in enumerate(pending):
        if deadline and time.monotonic() > deadline:
            total["deferred"] = len(pending) - i
            break
        try:
            c = build_for_record(db, llm, rec, ents)
        except LLMUnavailable as e:
            # pending_records only picks records with no notes, so every note of this ref is from this attempt
            db.q("delete from notes where ref_norm = %s", (rec["ref_norm"],))
            total["model_failures"] += 1
            streak += 1
            print(f"notes: model failed on {rec['ref_norm']}, left pending: {e}", file=sys.stderr)
            if streak >= MAX_CONSECUTIVE_MODEL_FAILURES:
                total["deferred"] = len(pending) - i - 1
                print("notes: model failed three times in a row, stopping", file=sys.stderr)
                break
            continue
        streak = 0
        total["records"] += 1
        total["parts"] += c["parts"]
        total["dropped_sentences"] += c["dropped_sentences"]
    return total


# ---- review CLI helpers ------------------------------------------------------------------------------
def pending_review(db, limit: int = 50) -> list[dict]:
    return db.q("select id, ref_norm, entity_id, part, body, created_at from notes where is_interpretation "
                "and status = 'draft' order by created_at limit %s", (limit,))


def review(db, note_id: int, decision: str, reviewer: str, comment: str | None = None) -> str:
    if decision not in ("reviewed", "rejected"):
        return "decision must be reviewed or rejected"
    if not reviewer or "@" in reviewer:
        return "reviewer must be a role label (COMPLIANCE_REVIEWER), never a name or address"
    row = db.one("update notes set status = %s, reviewed_by = %s, reviewed_at = now(), review_comment = %s "
                 "where id = %s and status = 'draft' returning id", (decision, reviewer,
                                                                     house_text(comment) if comment else None, note_id))
    return f"note {note_id} {decision}" if row else f"note {note_id} is not a draft"
