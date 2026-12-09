"""MCA and e-Gazette parsers on recorded fixtures (rule 10). No network, no browser."""
from datetime import date
from pathlib import Path

import pytest

from raas_compliance import browser
from raas_compliance.adapters import browser_sources as bs
from raas_compliance.adapters.base import HealthRule

FX = Path(__file__).parent / "fixtures" / "browser"


def read(p: str) -> bytes:
    return (FX / p).read_bytes()


# ---- MCA ----------------------------------------------------------------------------------------------
def test_mca_search_keeps_notifications_and_circulars_only():
    rows = bs.McaNotifications().parse_listing(read("mca_search_2026.json"), "")
    # 18 rows: 6 circulars, 7 notifications (two share G.S.R. 968(E)), 5 rule sections dropped
    assert len(rows) == 13
    assert {r.doc_type for r in rows} == {"circular", "notification"}
    top = rows[0]
    assert top.ref_raw == "General Circular No.06/2026"
    assert top.title.startswith("Relaxation of additional fee and extension of time for filing CRA-4")
    assert top.meta["mca_doc_id"] == 699851766
    assert top.url == ("https://www.mca.gov.in/bin/ebook/dms/getdocument?doc=Njk5ODUxNzY2"
                       "&docCategory=Circulars&type=open")
    assert top.issue_date is None          # the DMS search carries no date; the PDF does


def test_mca_refs_dedupe_two_copies_of_one_gsr():
    a = bs.McaNotifications()
    rows = a.parse_listing(read("mca_search_2026.json"), "")
    gc = a.build(rows[0], None, None, None)
    assert gc.ref_norm == "MCA GC 6/2026"
    gsr = [r for r in rows if r.ref_raw == "G.S.R. 968(E)"]
    assert len(gsr) == 2 and gsr[0].url != gsr[1].url
    norms = {a.build(r, None, None, None).ref_norm for r in gsr}
    assert norms == {"GSR 968(E)/2026"}     # year from the title ("... Amendment Rules, 2026.")


def test_mca_keep_filters_to_llp_filing_and_roc_items():
    a = bs.McaNotifications()
    rows = a.parse_listing(read("mca_search_2026.json"), "")
    kept = {r.ref_raw for r in rows if a.keep(r)}
    assert "General Circular No.06/2026" in kept           # extension of time for filing CRA-4
    assert "G.S.R. 300(E)" in kept                         # Registration Offices and Fees
    assert "G.S.R. 725(E)" not in kept                     # Indian Accounting Standards


def test_mca_pdf_gives_issue_date_and_dated_gsr_ref():
    a = bs.McaNotifications()
    c = next(r for r in a.parse_listing(read("mca_search_2026.json"), "") if r.ref_raw == "G.S.R. 968(E)")
    d = a.parse_detail(read("mca_gsr968_p1.pdf"), c, "application/pdf")
    assert d.pages == 1 and "CG-DL-E-04112026-277682" in d.text
    assert c.issue_date == date(2026, 11, 3)
    rec = a.build(c, d, "sha", "key")
    assert rec.ref_norm == "GSR 968(E)/2026" and rec.issue_date == date(2026, 11, 3)
    assert rec.source == "mca_notif" and rec.tier == 2 and rec.entity_type == ["LLP", "TRUST"]


def test_mca_issue_date_from_circular_header():
    # first lines of General Circular No. 06/2026 as extracted from the PDF (OCR turns "27th" into 27")
    head = ("General Circular No. 06/2026\nF.No. Policy-17/52/2020-CL-V\nGovernment of India\n"
            "Ministry of Corporate Affairs\nDated: 27\" October, 2026\nTo\nThe DGCoA,")
    assert bs.mca_issue_date(head) == date(2026, 10, 27)
    assert bs.mca_issue_date("New Delhi, the 3rd November, 2026") == date(2026, 11, 3)
    assert bs.mca_issue_date("Dated: 05.01.2026") == date(2026, 1, 5)


def test_mca_listing_chunks_and_contract():
    a = bs.McaNotifications()
    chunks = list(a.listing_urls(date(2022, 8, 22), backfill=True))
    keys = [k for k, _, _ in chunks]
    assert keys[0] == "y2022" and keys[-1] == "llp" and f"y{date.today().year}" in keys
    _, url, kw = chunks[0]
    assert url.startswith("https://www.mca.gov.in/bin/ebook/dms/searchDoc?") and "searchKeyword=2022" in url
    assert kw["headers"]["X-Requested-With"] == "XMLHttpRequest"
    assert a.phase == "D" and a.needs_browser is False and isinstance(a.health, HealthRule)
    with pytest.raises(ValueError):
        a.parse_listing(b'{"error": "x"}', "")


# ---- e-Gazette ----------------------------------------------------------------------------------------
def test_egazette_grid_rows():
    rows = bs.EGazette().parse_listing(read("egazette_finance_2026-11_p1.html"), "")
    assert len(rows) == 15
    r = next(x for x in rows if x.ref_raw == "CG-DL-E-30112026-278311")
    assert r.title == "Income tax (Tenth Amendment) Rules, 2026"
    assert r.department == "Department of Revenue" and r.meta["office"] == "Central Board of Direct Taxes"
    assert r.issue_date == date(2026, 11, 30) and r.meta["publish_date"] == "2026-11-30"
    assert r.pdf_url == "https://egazette.gov.in/WriteReadData/2026/278311.pdf" == r.url
    assert "Section 400" in r.meta["gazette_metadata"]


def test_egazette_keep_dea_and_revenue_only_for_finance():
    a = bs.EGazette()
    rows = a.parse_listing(read("egazette_finance_2026-11_p1.html"), "")
    depts = {r.department for r in rows if a.keep(r)}
    assert depts == {"Department of Revenue", "Department of Economic Affairs"}
    assert any(r.department == "Department of Financial Services" for r in rows)


def test_egazette_pages_joined_and_deduped():
    page = read("egazette_finance_2026-11_p1.html")
    rows = bs.EGazette().parse_listing(page + browser.PAGE_BREAK + page, "")
    assert len(rows) == 15


def test_egazette_ref_is_gazette_id_with_gsr_aliases():
    a = bs.EGazette()
    c = a.parse_listing(read("egazette_finance_2026-11_p1.html"), "")[2]
    from raas_compliance.adapters.base import Detail
    d = Detail(text="G.S.R. 812(E).- In exercise of the powers conferred by section 400 ...", pages=1)
    rec = a.build(c, d, None, None)
    assert rec.ref_norm == "CG-DL-E-30112026-278311"
    assert rec.aliases == ["GSR 812(E)/2026"]
    assert rec.source == "egazette" and rec.tier == 2


def test_egazette_chunks_are_browser_steps_per_ministry_month():
    a = bs.EGazette()
    assert a.needs_browser is True and a.phase == "D"
    chunks = list(a.listing_urls(date(2022, 8, 22), backfill=True))
    assert chunks[0][0] == "18:2022-08" and {k.split(":")[0] for k, _, _ in chunks} == {"18", "21", "80"}
    _, url, kw = chunks[0]
    assert url == "https://egazette.gov.in/"
    steps = kw["browser"]["steps"]
    assert {"select": "#ddlMinistry", "value": "18"} in steps and {"select": "#ddlmonth", "value": "8"} in steps
    assert len(list(a.listing_urls(None, backfill=False))) == 6


# ---- browser helper (no browser is launched) ----------------------------------------------------------
def test_browser_refuses_hosts_outside_allowlist():
    with pytest.raises(ValueError):
        browser.render("https://www.sebi.gov.in/")
    with pytest.raises(ValueError):
        browser.render("http://egazette.gov.in/")          # https only
    assert browser.check_host("https://www.mca.gov.in/x") == "www.mca.gov.in"


def test_browser_robots_reading():
    rp = browser.robots_from(200, "User-agent: *\nDisallow: /private/\n")
    assert rp is not None and not rp.can_fetch("x", "https://egazette.gov.in/private/a")
    assert browser.robots_from(404, "") is None
    assert browser.robots_from(200, "<!DOCTYPE html><html>error</html>") is None
