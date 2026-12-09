"""Verbatim text extraction by code (rule 3). PDF pages are joined with a form feed, so page N of a
quote is 1 + the number of form feeds before it. Nothing here paraphrases or reflows meaning."""
from __future__ import annotations

import re
from dataclasses import dataclass

from selectolax.parser import HTMLParser

FF = "\f"


@dataclass
class Extracted:
    text: str
    pages: int


def pdf_text(content: bytes) -> Extracted:
    import pymupdf  # imported lazily: heavy, and not needed by listing parsers

    with pymupdf.open(stream=content, filetype="pdf") as doc:
        pages = [_tidy(p.get_text("text")) for p in doc]
    return Extracted(FF.join(pages), len(pages))


def html_text(content: bytes | str, selector: str | None = None) -> Extracted:
    raw = decode(content) if isinstance(content, bytes) else content
    tree = HTMLParser(raw)
    for bad in tree.css("script, style, noscript, header, footer, nav"):
        bad.decompose()
    node = tree.css_first(selector) if selector else (tree.body or tree.root)
    if node is None:
        node = tree.body or tree.root
    return Extracted(_tidy(node.text(separator="\n", strip=False)), 1)


def decode(content: bytes) -> str:
    """UTF-8 if it decodes cleanly, else Windows-1252 (several .gov.in pages mix the two)."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", "replace")


def _tidy(s: str) -> str:
    lines = [re.sub(r"[ \t\r\v ]+", " ", x).strip() for x in s.split("\n")]
    out, blank = [], False
    for x in lines:
        if x:
            out.append(x)
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def page_of(text: str, offset: int) -> int:
    return text.count(FF, 0, max(0, offset)) + 1


def flat(text: str) -> str:
    """Whitespace-insensitive view for searching quotes across line breaks."""
    return re.sub(r"\s+", " ", text)


def locate(text: str, quote: str) -> int | None:
    """Page of `quote` in `text` (whitespace-insensitive), or None if it is not there verbatim."""
    if not quote:
        return None
    i = text.find(quote)
    if i >= 0:
        return page_of(text, i)
    pattern = r"\s+".join(re.escape(w) for w in quote.split())
    m = re.search(pattern, text)
    return page_of(text, m.start()) if m else None


def sentence_around(text: str, start: int, end: int, limit: int = 400) -> str:
    """The sentence (or line block) that contains [start, end), verbatim, trimmed to `limit` chars."""
    a = max(text.rfind(". ", 0, start), text.rfind("\n\n", 0, start), text.rfind(FF, 0, start))
    a = 0 if a < 0 else a + 1
    b_candidates = [x for x in (text.find(". ", end), text.find("\n\n", end), text.find(FF, end)) if x >= 0]
    b = min(b_candidates) + 1 if b_candidates else len(text)
    s = text[a:b].strip()
    if len(s) > limit:
        lo = max(a, start - limit // 2)
        s = text[lo: min(len(text), lo + limit)].strip()
    return s
