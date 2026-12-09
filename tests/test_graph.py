from datetime import date
from pathlib import Path

from raas_compliance import graph
from raas_compliance.textx import html_text, pdf_text

FX = Path(__file__).parent / "fixtures"


def test_trigger_sentence_links_with_quote_and_page():
    text = ("Page one text.\f2. In supersession of Notification No. FEMA 8/2000-RB dated May 3, 2000, the "
            "Reserve Bank makes the following regulations. 3. The A.P. (DIR Series) Circular No. 19 dated "
            "January 12, 2026 stands withdrawn.")
    links = graph.parse_links("FEMA 8(R)/2026-RB", text, date(2026, 1, 12), "RBI")
    by = {(l.to_ref, l.relation): l for l in links}
    sup = by[("FEMA 8/2000-RB", "supersedes")]
    assert sup.page == 2 and "In supersession of Notification No. FEMA 8/2000-RB" in sup.quote
    assert ("RBI AP DIR 19/2025-26", "withdraws") in by


def test_md_annex_consolidates_every_listed_circular():
    t = html_text((FX / "rbi/rbi_md_oi.html").read_bytes(), "table.td, .tablebg, #doublescroll").text
    links = graph.parse_links("RBI FED MD 15/2024-25", t, None, "RBI", ("RBI/FED/2024-25/121",))
    cons = {l.to_ref for l in links if l.relation == "consolidates"}
    assert {"RBI AP DIR 12/2022-23", "RBI AP DIR 9/2024-25", "RBI AP DIR 2/2026-27"} <= cons
    assert all(l.from_ref == "RBI FED MD 15/2024-25" for l in links)
    assert not any(l.to_ref in ("RBI FED MD 15/2024-25", "RBI/FED/2024-25/121") for l in links)


def test_master_circular_rescinds_by_date():
    x = pdf_text((FX / "sebi/sebi_mc_104743_p1-3.pdf").read_bytes())
    hits = graph.dated_targets(x.text)
    assert hits and hits[0][0] == "master circular" and hits[0][1] == date(2025, 8, 13)
    assert "shall stand rescinded" in hits[0][2] and hits[0][3] == 1


def test_no_self_links_and_no_noref_links():
    text = "This circular SEBI/HO/MRD/P/CIR/2026/5 supersedes SEBI/HO/MRD/P/CIR/2026/5."
    assert graph.parse_links("SEBI/HO/MRD/P/CIR/2026/5", text, None, "SEBI") == []
