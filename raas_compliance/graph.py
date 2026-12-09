"""C1: supersession graph, deterministic first.

Three parsers, all `method = parsed`, each link carrying the verbatim sentence it came from and its page:

1. Trigger sentences. A sentence with a supersession verb ("supersede", "stand rescinded", "withdrawn",
   "repealed", "amended", "consolidated", "in exercise of the powers") and a reference number in it.
2. Annex lists. A heading such as "List of Circulars which have been consolidated" or "Annexure: List of
   circulars rescinded" followed by references, up to the next heading of the same kind.
3. Dated references. "the Master Circular dated August 13, 2025 shall stand rescinded": no number, so the
   record of the same source and document type issued that day is looked up. Exactly one match or nothing.

The model is never used to create an effective link. `propose_with_model` only stores `method = model`
links, which stay draft until a person reviews them (rule 3).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from . import refs
from .textx import FF, page_of

TRIGGERS = [
    ("withdraws", re.compile(r"\b(?:stands?\s+withdrawn|hereby\s+withdrawn|are\s+withdrawn|is\s+withdrawn|withdrawal\s+of)\b", re.I)),
    ("supersedes", re.compile(r"\b(?:supersed\w*|supersession|stands?\s+rescinded|shall\s+stand\s+rescinded|hereby\s+rescinded|rescission|repeal\w*)\b", re.I)),
    ("consolidates", re.compile(r"\b(?:consolidated\s+in\s+this|have\s+been\s+consolidated|consolidates)\b", re.I)),
    ("amends", re.compile(r"\b(?:hereby\s+amended|further\s+to\s+amend|to\s+amend|amendment\s+to|in\s+partial\s+modification\s+of|stands?\s+modified|shall\s+be\s+substituted)\b", re.I)),
    ("implements", re.compile(r"\bin\s+exercise\s+of\s+the\s+powers\s+conferred\b", re.I)),
]
ANNEX = re.compile(r"(?im)^\s*(?:Annex(?:ure)?|Appendix|Schedule)?[\s\w.:-]{0,20}List\s+of\s+(?:the\s+)?"
                   r"(?:Master\s+)?Circulars?[^\n]{0,80}?(consolidated|rescinded|superseded|withdrawn|repealed)[^\n]*$")
ANNEX_END = re.compile(r"(?im)^\s*(?:Annex(?:ure)?|Appendix|Schedule|Part)\s+[A-Z0-9IVX]+\b")
DATED = re.compile(r"\b(Master\s+Circular|Master\s+Direction|Circular|Notification)\s+dated\s+"
                   r"([A-Z][a-z]+\.?\s+\d{1,2},?\s+(?:19|20)\d{2})", re.I)
ANNEX_RELATION = {"consolidated": "consolidates", "rescinded": "supersedes", "superseded": "supersedes",
                  "withdrawn": "withdraws", "repealed": "supersedes"}


@dataclass(frozen=True)
class Link:
    from_ref: str
    to_ref: str
    relation: str
    quote: str
    page: int


_ABBR = {"no", "nos", "rs", "dr", "viz", "ie", "eg", "ltd", "co", "sr", "vol", "para", "paras", "reg", "regn",
         "sec", "cl", "art", "fig", "govt", "dept", "ap", "p", "e", "u", "s", "f", "vs", "etc", "w.e.f", "inc",
         "st", "mr", "ms", "smt", "shri", "id", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept",
         "oct", "nov", "dec"}
_BOUNDARY = re.compile(r"\.\s+(?=[A-Z0-9(\"\N{LEFT DOUBLE QUOTATION MARK}])|\n{2,}|" + FF)


def _sentences(text: str):
    """(start, end) spans of sentences. A period ends a sentence unless it closes an abbreviation
    ('No.', 'A.P.', 'Rs.'), a paragraph number ('2.') or a single letter."""
    start = 0
    for m in _BOUNDARY.finditer(text):
        if m.group(0).startswith("."):
            word = re.search(r"([A-Za-z.]+|\d+)$", text[max(start, m.start() - 12):m.start()])
            w = word.group(1).lower().strip(".") if word else ""
            if not w or w.isdigit() or len(w) == 1 or w in _ABBR or w.replace(".", "") in _ABBR:
                continue
            end = m.start() + 1
        else:
            end = m.start()
        if end > start:
            yield start, end
        start = m.end()
    if start < len(text):
        yield start, len(text)


def _quote(text: str, a: int, b: int, limit: int = 400) -> str:
    q = text[a:b].strip()
    if len(q) > limit:
        q = q[:limit].rsplit(" ", 1)[0]
    return q


def parse_links(own_ref: str, text: str, issue_date: date | None, issuer: str | None,
                aliases: tuple[str, ...] = ()) -> list[Link]:
    own = {own_ref, *aliases}
    out: dict[tuple[str, str], Link] = {}

    def add(to: str, rel: str, quote: str, page: int) -> None:
        if to in own or to.startswith("NOREF"):
            return
        key = (to, rel)
        if key not in out:
            out[key] = Link(own_ref, to, rel, quote, page)

    # 2. annex lists first: they are the most explicit
    for m in ANNEX.finditer(text):
        rel = ANNEX_RELATION[m.group(1).lower()]
        body_start = m.end()
        end_m = ANNEX_END.search(text, body_start + 1)
        body_end = min(end_m.start() if end_m else len(text), body_start + 20000)
        heading = m.group(0).strip()
        for f in refs.find_refs(text[body_start:body_end], issuer=issuer, when=None):
            add(f.norm, rel, f"{heading} ... {f.raw}", page_of(text, body_start + f.start))
    # 1. trigger sentences
    for a, b in _sentences(text):
        sent = text[a:b]
        for rel, rx in TRIGGERS:
            if not rx.search(sent):
                continue
            for f in refs.find_refs(sent, issuer=issuer, when=issue_date):
                add(f.norm, rel, _quote(text, a, b), page_of(text, a))
            break   # first (strongest) trigger in the sentence decides the relation
    return list(out.values())


def dated_targets(text: str) -> list[tuple[str, date, str, int]]:
    """(document kind, date, quote, page) for 'X dated <date> shall stand rescinded/superseded'."""
    out = []
    for a, b in _sentences(text):
        sent = text[a:b]
        if not re.search(r"rescind|supersed|withdrawn|repeal", sent, re.I):
            continue
        for m in DATED.finditer(sent):
            from .adapters.base import parse_date
            d = parse_date(m.group(2))
            if d:
                out.append((m.group(1).lower(), d, _quote(text, a, b), page_of(text, a)))
    return out


# ---- database side ---------------------------------------------------------------------------------
STATUS_FOR = {"supersedes": "superseded", "consolidates": "superseded", "withdraws": "withdrawn", "amends": "amended"}
RANK = {"in_force": 0, "draft": 0, "amended": 1, "superseded": 2, "withdrawn": 3}


def build(db, since_id: int = 0, limit: int = 5000) -> dict:
    """Parse links for records with text and id > since_id, then recompute statuses. Returns counts."""
    rows = db.q("select id, ref_norm, aliases, source, doc_type, issue_date, text, meta from records "
                "where text is not null and id > %s order by id limit %s", (since_id, limit))
    added = dated = 0
    for r in rows:
        issuer = (r["meta"] or {}).get("issuer")
        for link in parse_links(r["ref_norm"], r["text"], r["issue_date"], issuer, tuple(r["aliases"] or ())):
            added += db.add_link(link.from_ref, _resolve(db, link.to_ref), link.relation, link.quote,
                                 link.page, "parsed")
        for kind, d, quote, page in dated_targets(r["text"]):
            hits = db.q("select ref_norm from records where source = %s and doc_type = %s and issue_date = %s "
                        "and ref_norm <> %s", (r["source"], r["doc_type"], d, r["ref_norm"]))
            if len(hits) == 1:
                dated += db.add_link(r["ref_norm"], hits[0]["ref_norm"], "supersedes", quote, page, "parsed")
    changed = apply_statuses(db)
    return {"records": len(rows), "links_added": added, "dated_links_added": dated, "status_changes": changed,
            "max_id": rows[-1]["id"] if rows else since_id}


def _resolve(db, ref: str) -> str:
    """A link to an alias points at the record's canonical ref_norm."""
    row = db.one("select ref_norm from records where %s = any(aliases) limit 1", (ref,))
    return row["ref_norm"] if row else ref


def apply_statuses(db) -> int:
    """Strongest effective relation wins: withdrawn > superseded > amended. Drafts stay drafts."""
    n = 0
    for r in db.q("select l.to_ref, l.relation from effective_links l where l.relation in "
                  "('supersedes','consolidates','withdraws','amends')"):
        target = STATUS_FOR[r["relation"]]
        cur = db.one("select status from records where ref_norm = %s", (r["to_ref"],))
        if cur is None or cur["status"] == "draft" or RANK[cur["status"]] >= RANK[target]:
            continue
        db.set_status(r["to_ref"], target)
        n += 1
    return n


def propose_with_model(db, llm, limit: int = 20) -> int:
    """Sentences with a supersession verb but no parseable reference: ask the local model which candidate
    record (same issuer, dated within the sentence's date) is meant. Stored as method=model (draft)."""
    if llm is None:
        return 0
    n = 0
    rows = db.q("select ref_norm, source, doc_type, text from records where text is not null "
                "and not exists (select 1 from links where from_ref = records.ref_norm and method = 'model') "
                "order by id desc limit %s", (limit,))
    schema = {"type": "object", "properties": {"index": {"type": "integer"}}, "required": ["index"]}
    system = ("You match a sentence from a regulation to the one earlier document it withdraws or replaces. "
              "Answer with the index of the candidate, or -1 if none clearly matches.")
    for r in rows:
        for kind, d, quote, page in dated_targets(r["text"]):
            cands = db.q("select ref_norm, title, issue_date from records where source = %s and issue_date = %s "
                         "and ref_norm <> %s limit 8", (r["source"], d, r["ref_norm"]))
            if len(cands) < 2:
                continue   # 0: nothing to choose, 1: the parsed path already linked it
            user = "Sentence: " + quote + "\nCandidates:\n" + "\n".join(
                f"{i}. {c['title']} ({c['issue_date']})" for i, c in enumerate(cands))
            ans = llm.ask("supersession_match", system, user, schema, max_tokens=8)
            i = ans.get("index", -1)
            if isinstance(i, int) and 0 <= i < len(cands):
                n += db.add_link(r["ref_norm"], cands[i]["ref_norm"], "supersedes", quote, page, "model")
    return n
