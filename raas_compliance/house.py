"""House text rules for anything a person reads (rule 9).

Times New Roman, no em dashes, no en dashes, no semicolons. `house_text` enforces this on text the
tracker or the model writes. Verbatim source quotes are exempt: rule 3 requires them exactly as
printed, so they are shown in quotation marks and never rewritten (FLAGS F-14).
"""
from __future__ import annotations

import html
import re

EN = "\N{EN DASH}"
EM = "\N{EM DASH}"
BAR = "\N{HORIZONTAL BAR}"
MINUS = "\N{MINUS SIGN}"
FONT = "'Times New Roman', Times, serif"

_RANGE = re.compile(rf"(\d)\s*[{EN}{EM}{BAR}]\s*(\d)")
_DASH = re.compile(rf"\s*[{EN}{EM}{BAR}]\s*|\s+--\s+")
_SEMI = re.compile(r"\s*;\s*([a-zA-Z]?)")


def house_text(s: str) -> str:
    if not s:
        return s
    s = s.replace(MINUS, "-")
    s = _RANGE.sub(r"\1 to \2", s)
    s = _DASH.sub(", ", s)

    def _semi(m: re.Match) -> str:
        nxt = m.group(1)
        return ". " + nxt.upper() if nxt else ". "
    s = _SEMI.sub(_semi, s)
    s = re.sub(r",\s*,", ",", s)
    s = re.sub(r"\.\s*\.", ".", s)
    s = re.sub(r"\s+([,.])", r"\1", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def violations(s: str) -> list[str]:
    out = []
    if EN in s:
        out.append("en dash")
    if EM in s:
        out.append("em dash")
    if ";" in s:
        out.append("semicolon")
    return out


def esc(s: str | None) -> str:
    return html.escape(s or "", quote=False)


def page(title: str, body_html: str) -> str:
    """A complete HTML document in the house font. `title` is house-checked by the caller."""
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<title>{esc(title)}</title>"
        f"<style>body,table,td,th,p,li,h1,h2,h3,blockquote{{font-family:{FONT}}}"
        "body{font-size:12pt;color:#111;max-width:900px}"
        "table{border-collapse:collapse}td,th{border:1px solid #999;padding:3px 6px;vertical-align:top}"
        "blockquote{margin:4px 0 4px 16px;color:#333}.interp{color:#7a4b00}.tag{font-size:10pt;color:#555}"
        "</style></head>"
        f"<body>{body_html}</body></html>"
    )
