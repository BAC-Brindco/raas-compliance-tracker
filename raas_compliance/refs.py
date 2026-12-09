"""Reference-number normaliser (rule 6: dedupe on the normalised ref, never on URL alone).

`normalise(raw, issuer, when)` turns any printed form of a reference into one canonical string:

    "SEBI/HO/MRD/MRD-PoD-3/P/CIR/2026/012"        -> "SEBI/HO/MRD/MRD-POD-3/P/CIR/2026/12"
    "Notification No. FEMA 8 (R)/2026-RB"          -> "FEMA 8(R)/2026-RB"
    "A.P. (DIR Series) Circular No. 09" + FY        -> "RBI AP DIR 9/2026-27"
    "G.S.R. 646 (E)" + 2022                         -> "GSR 646(E)/2022"

`find_refs(text)` finds every reference in free text (used by supersession parsing).
Numberless items key on source, issue date and normalised title (`noref_key`).
Short forms that repeat across issuers ("Circular No. 12/2026") get an issuer prefix.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from .vendor.events_bot.dedupe import normalise_title

DASHES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_DASH_RX = re.compile(f"[{DASHES}]")


def clean(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw or "")
    s = _DASH_RX.sub("-", s).replace("\u00a0", " ")
    s = re.sub(r"\s*/\s*", "/", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(" .,;:")


def _nz(seg: str) -> str:
    """Strip leading zeros from an all-digit segment ('012' -> '12', '0' stays)."""
    return str(int(seg)) if seg.isdigit() else seg


def _slash_norm(s: str) -> str:
    """Upper-case, no spaces, leading zeros stripped from all-digit segments between / and -."""
    s = re.sub(r"\s+", "", s.upper())
    return "/".join("-".join(_nz(p) for p in seg.split("-")) for seg in s.split("/"))


def fy_of(d: date) -> str:
    """Indian fiscal year of a date: 12 Jan 2026 -> '2025-26'."""
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


@dataclass(frozen=True)
class Pattern:
    name: str
    rx: re.Pattern
    issuer: str | None = None       # pattern only applies for this issuer (None: any)


_P = [
    # SEBI circulars, master circulars, gazette notifications: SEBI/HO/.../P/CIR/2026/12, SEBI/LAD-NRO/GN/2026/291
    Pattern("sebi", re.compile(r"\bSEBI/[A-Z0-9()&\-./]+?/(?:19|20)\d{2}/\d+\b", re.I)),
    # SEBI new-style numbers (2025 onward): HO/47/11/12(2)2025-IMD-POD2/I/1234/2025
    Pattern("sebi_ho", re.compile(r"\bHO/\d+/\d+/\d+\(\d+\)(?:19|20)\d{2}-[A-Z0-9\-]+/[A-Z]/\d+/(?:19|20)\d{2}\b", re.I)),
    # RBI/2026-27/45 and department forms such as RBI/FED/2024-25/121
    Pattern("rbi_cir", re.compile(r"\bRBI/(?:[A-Z]{2,6}/)?(?:19|20)\d{2}-\d{2}/\d+\b", re.I)),
    # FEMA 401/2026-RB, FEMA.396(5)/2026-RB, FEMA 5(R)(6)/2026-RB, FEMA 23(R)/(1)/2026-RB
    Pattern("fema", re.compile(r"\bFEMA\s*\.?\s*(\d+)\s*(\(\s*[A-Z0-9]+\s*\))?\s*/?\s*(\(\s*\d+\s*\))?\s*/\s*((?:19|20)\d{2})\s*-\s*RB\b", re.I)),
    Pattern("rbi_md", re.compile(r"\b(?:FED\s+)?Master\s+Directions?\s*(?:No\.?|-)?\s*(\d+)/((?:19|20)\d{2}-\d{2})\b", re.I)),
    Pattern("ap_dir", re.compile(r"\bA\.\s*P\.\s*\(\s*DIR\s+Series\s*\)\s*Circular\s+No\.?\s*(\d+)", re.I)),
    Pattern("rbi_pr", re.compile(r"\bPress\s+Release\s*:?\s*((?:19|20)\d{2}-(?:19|20)\d{2})/(\d+)", re.I)),
    Pattern("gsr", re.compile(r"\b(G\.?\s?S\.?\s?R\.?|S\.?\s?O\.?)\s*(\d+)\s*(\(\s*E\s*\))?(?=[^\w(]|$)", re.I)),
    # The id part is 6 digits. No closing boundary: PDF text can glue a page number on ("-2776822" is 277682 + 2).
    Pattern("gazette_id", re.compile(r"\bCG-[A-Z]{2}-[EW]-\d{8}-\d{6}", re.I)),
    # NSE and NSE Clearing share one number series: NCL/CMPT/73996 is NSE/CMPT/73996. The lookahead keeps
    # NSE/CML/2026/10 (a master circular, year then number) from reading as NSE/CML/2026.
    Pattern("nse", re.compile(r"\b(?:NSE|NCL)/([A-Z]{2,8})/(\d{3,7})\b(?!/\d)", re.I)),
    Pattern("mcx", re.compile(r"\bMCX(?:CCL)?/[A-Z&\-]+/\d+/(?:19|20)\d{2}\b", re.I)),
    # NSDL/POLICY/2026/191, NSDL/SPEED-E/POLICY/2026/10, NSDL/POLICY/DDP/2022/3
    Pattern("nsdl", re.compile(r"\bNSDL/[A-Z][A-Z\-]*(?:/[A-Z]+)*/(?:19|20)\d{2}/\d+\b", re.I)),
    Pattern("cdsl", re.compile(r"\bCDSL/[A-Z0-9/\-]+?/(?:19|20)\d{2}/\d+\b", re.I)),
    Pattern("cdsl_dp", re.compile(r"\bDP-?(?:19|20)\d{2}-\d+\b", re.I)),
    Pattern("amfi", re.compile(r"\bAMFI/[A-Z0-9/\-]+?/(?:19|20)\d{2}(?:-\d{2})?\b", re.I)),
    Pattern("ifsca", re.compile(r"\bIFSCA/[A-Z0-9()/\-.]+?/(?:19|20)\d{2}(?:-\d{2})?/\d+\b", re.I)),
    Pattern("fiu", re.compile(r"\bF\.?\s?No\.?\s*(9-\d+/(?:19|20)\d{2}/[A-Z]+/FIU-IND[A-Z0-9/\-]*)", re.I)),
    Pattern("fiu_order", re.compile(r"\bOrder[\s-]+in[\s-]+original\s+No\.?\s*(\d+)/DIR/FIU-IND/((?:19|20)\d{2})", re.I)),
    # corrections (C1-2024-25773) keep their own key so they never overwrite the original document
    Pattern("fr_doc", re.compile(r"\bFR\s+Doc\.?\s*((?:C\d-)?(?:19|20)\d{2}-\d{4,6})\b", re.I)),
    Pattern("sec_rel", re.compile(r"\bRelease\s+Nos?\.?\s*((?:33|34|39|40|IA|IC|AA|BHCA)-\d{4,6})\b", re.I)),
    Pattern("irs_ir", re.compile(r"\bIR-((?:19|20)\d{2})-(\d{1,4})\b")),
    Pattern("irs_td", re.compile(r"\bT\.\s?D\.\s*(\d{4,5})\b")),
    Pattern("irs_reg", re.compile(r"\bREG-(\d{6})-(\d{2})\b")),
    Pattern("irs", re.compile(r"\b(Notice|Rev\.?\s?Proc\.?|Rev\.?\s?Rul\.?|Announcement)\s+((?:19|20)\d{2}-\d+)\b", re.I)),
    Pattern("bill", re.compile(r"\bBill\s+No\.?\s*(\d+)\s+of\s+((?:19|20)\d{2})\b", re.I)),
    Pattern("prid", re.compile(r"\bPRID\s*=?\s*(\d{6,8})\b", re.I)),
    Pattern("bse", re.compile(r"\b((?:19|20)\d{6})-(\d+)\b"), issuer="BSE"),
    # Issuer-qualified short forms
    Pattern("pr_no", re.compile(r"\bPR\s+No\.?\s*(\d+)/((?:19|20)\d{2})\b", re.I), issuer="SEBI"),
    Pattern("cbdt", re.compile(r"\b(Circular|Notification)\s+No\.?\s*(\d+)/((?:19|20)\d{2})\b", re.I), issuer="CBDT"),
    Pattern("mca_gc", re.compile(r"\bGeneral\s+Circular\s+No\.?\s*(\d+)/((?:19|20)\d{2})\b", re.I), issuer="MCA"),
    # NSE IX and its clearing house print NSEIFSC/<DEPT>/<N> and NICCL/<DEPT>/<N>. Their "Circular Ref. No: 379/2026"
    # numbers collide between the two companies, so they are kept in meta only and never used as a key.
    Pattern("nseix", re.compile(r"\b(NSEIFSC|NICCL)/([A-Z&]+)/(\d+)\b", re.I)),
    # India INX uses the BSE scheme: <yyyymmdd>-<n>
    Pattern("inx", re.compile(r"\b((?:19|20)\d{6})-(\d+)\b"), issuer="INX"),
    # AMFI prints refs without the AMFI/ prefix: 135/BP/123/2025-26, 35P/MEM-COR/12/2024-25
    Pattern("amfi_bare", re.compile(r"\b(?:135/BP|35P/MEM-COR)/[0-9A-Z\-]+/(?:19|20)\d{2}-\d{2}\b", re.I), issuer="AMFI"),
]


def _canon(p: Pattern, m: re.Match, when: date | None, fy: str | None) -> str:
    g = m.group
    n = p.name
    if n in ("sebi", "rbi_cir", "mcx", "nsdl", "cdsl", "amfi", "ifsca"):
        return _slash_norm(g(0))
    if n == "nse":
        return f"NSE/{g(1).upper()}/{_nz(g(2))}"
    if n == "amfi_bare":
        return "AMFI/" + _slash_norm(g(0))
    if n == "irs_ir":
        return f"IRS IR-{g(1)}-{_nz(g(2))}"
    if n == "irs_td":
        return f"IRS TD {g(1)}"
    if n == "irs_reg":
        return f"IRS REG-{g(1)}-{g(2)}"
    if n == "sebi_ho":
        return "SEBI " + _slash_norm(g(0))
    if n == "fema":
        num = _nz(g(1)) + "".join(re.sub(r"\s+", "", x).upper() for x in (g(2), g(3)) if x)
        return f"FEMA {num}/{g(4)}-RB"
    if n == "rbi_md":
        return f"RBI FED MD {_nz(g(1))}/{g(2)}"
    if n == "ap_dir":
        return f"RBI AP DIR {_nz(g(1))}/{fy or (fy_of(when) if when else 'NOFY')}"
    if n == "rbi_pr":
        return f"RBI PR {g(1)}/{_nz(g(2))}"
    if n == "gsr":
        kind = "GSR" if g(1).upper().replace(".", "").replace(" ", "").startswith("G") else "SO"
        e = "(E)" if g(3) else ""
        return f"{kind} {_nz(g(2))}{e}/{when.year}" if when else f"{kind} {_nz(g(2))}{e}"
    if n == "gazette_id":
        return g(0).upper()
    if n == "cdsl_dp":
        return "CDSL " + re.sub(r"^DP-?", "DP", g(0).upper())
    if n == "fiu":
        return "FIU-IND F.NO " + _slash_norm(g(1))
    if n == "fiu_order":
        return f"FIU-IND ORDER {_nz(g(1))}/{g(2)}"
    if n == "fr_doc":
        return f"FR {g(1)}"
    if n == "sec_rel":
        return f"SEC {g(1).upper()}"
    if n == "irs":
        kind = re.sub(r"[\s.]+", " ", g(1).upper()).strip()
        return f"IRS {kind} {g(2)}"
    if n == "bill":
        return f"BILL {_nz(g(1))}/{g(2)}"
    if n == "prid":
        return f"PIB PRID {g(1)}"
    if n == "bse":
        return f"BSE {g(1)}-{_nz(g(2))}"
    if n == "pr_no":
        return f"SEBI PR {_nz(g(1))}/{g(2)}"
    if n == "cbdt":
        return f"CBDT {g(1).upper()} {_nz(g(2))}/{g(3)}"
    if n == "mca_gc":
        return f"MCA GC {_nz(g(1))}/{g(2)}"
    if n == "nseix":
        return f"NSEIX {g(1).upper()}/{g(2).upper()}/{_nz(g(3))}"
    if n == "inx":
        return f"INX {g(1)}-{_nz(g(2))}"
    raise AssertionError(n)


_DATE_NEAR = re.compile(r"^\W{0,20}(?:dated\s+)?([A-Z][a-z]+\.?\s+\d{1,2},?\s+(?:19|20)\d{2})")


def _parse_near_date(s: str) -> date | None:
    from datetime import datetime
    t = re.sub(r"\s+", " ", s.replace(",", "")).strip()
    for fmt in ("%B %d %Y", "%b %d %Y", "%b. %d %Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


@dataclass(frozen=True)
class FoundRef:
    raw: str
    norm: str
    kind: str
    start: int
    end: int


def _applicable(p: Pattern, issuer: str | None) -> bool:
    return p.issuer is None or (issuer is not None and p.issuer == issuer.upper())


def find_refs(text: str, issuer: str | None = None, when: date | None = None,
              fy: str | None = None) -> list[FoundRef]:
    """Every reference in `text`, left to right, without overlaps. Offsets point into `clean`-ed text
    only when the text was already clean, so callers quote `raw` (the exact matched source string)."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _DASH_RX.sub("-", t)
    t = re.sub(r"[ \t]*/[ \t]*", "/", t)
    hits: list[FoundRef] = []
    taken: list[tuple[int, int]] = []
    for p in _P:
        if not _applicable(p, issuer):
            continue
        for m in p.rx.finditer(t):
            a, b = m.span()
            if any(a < y and x < b for x, y in taken):
                continue
            # AP DIR numbers are only meaningful with a fiscal year. Take the nearest RBI/YYYY-YY before it.
            local_fy = fy
            if p.name == "ap_dir" and local_fy is None:
                prev = list(re.finditer(r"RBI/((?:19|20)\d{2}-\d{2})/", t[max(0, a - 200):a]))
                local_fy = prev[-1].group(1) if prev else None
                if local_fy is None:
                    # Annex tables print the circular's date next to it: "Circular No. 12 ... August 22, 2022"
                    nd = _DATE_NEAR.search(t[b:b + 120]) or _DATE_NEAR.search(t[b:b + 120].replace("\n", " "))
                    nd_date = _parse_near_date(nd.group(1)) if nd else None
                    if nd_date:
                        local_fy = fy_of(nd_date)
                if local_fy is None and when is None:
                    continue
            hits.append(FoundRef(m.group(0), _canon(p, m, when, local_fy), p.name, a, b))
            taken.append((a, b))
    return sorted(hits, key=lambda h: h.start)


def normalise(raw: str, issuer: str | None = None, when: date | None = None, fy: str | None = None) -> str | None:
    """Canonical form of one printed reference, or None if it matches no known pattern."""
    s = clean(raw)
    if not s:
        return None
    found = find_refs(s, issuer=issuer, when=when, fy=fy)
    if found:
        return found[0].norm
    return None


def noref_key(source: str, issue_date: date | None, title: str) -> str:
    """Dedupe key for items without a number: source, issue date and normalised title (rule 6)."""
    d = issue_date.isoformat() if issue_date else "nodate"
    return f"NOREF:{source}:{d}:{normalise_title(title)[:160]}"
