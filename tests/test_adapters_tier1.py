"""Parse tests on recorded fixtures (rule 10). No network."""
from datetime import date
from pathlib import Path

from raas_compliance.adapters import gov, rbi, sebi
from raas_compliance.adapters.base import Candidate

FX = Path(__file__).parent / "fixtures"


def read(p: str) -> bytes:
    return (FX / p).read_bytes()


# ---- SEBI -----------------------------------------------------------------------------------------
def test_sebi_master_circular_listing():
    rows = sebi.SebiMasterCirculars().parse_listing(read("sebi/sebi_mc.html"), "")
    assert len(rows) == 25
    top = rows[0]
    assert top.title == "Master Circular for Debenture Trustees"
    assert top.issue_date == date(2026, 9, 28)
    assert top.url.endswith("_104743.html") and top.meta["sebi_id"] == 104743


def test_sebi_ajax_page_and_range():
    rows = sebi.SebiMasterCirculars().parse_listing(read("sebi/sebi_mc_p3.html"), "")
    assert len(rows) == 25
    rng = sebi.SebiMasterCirculars().parse_listing(read("sebi/sebi_mc_range.html"), "")
    assert [r.issue_date for r in rng] == [date(2022, 12, 19), date(2022, 11, 7), date(2022, 11, 7)]


def test_sebi_regulations_take_last_amended_date():
    rows = sebi.SebiRegulations().parse_listing(read("sebi/sebi_regs.html"), "")
    assert len(rows) >= 40
    mf = next(r for r in rows if "Mutual Funds) Regulations, 2026" in r.title)
    assert mf.issue_date == date(2026, 10, 10)
    assert mf.meta["issued_year"] == 2026


def test_sebi_gazette_listing():
    rows = sebi.SebiGazette().parse_listing(read("sebi/sebi_gn.html"), "")
    assert rows[0].issue_date == date(2026, 9, 29) and "BSE Clearing" in rows[0].title


def test_sebi_detail_points_to_pdf_and_pdf_carries_ref():
    a = sebi.SebiMasterCirculars()
    c = a.parse_listing(read("sebi/sebi_mc.html"), "")[0]
    d = a.parse_detail(read("sebi/sebi_mc_detail.html"), c, "text/html")
    assert d.pdf_url == "https://www.sebi.gov.in/sebi_data/attachdocs/sep-2026/1790593347737.pdf"
    pdf = a.parse_detail(read("sebi/sebi_mc_104743_p1-3.pdf"), c, "application/pdf")
    assert "MASTER CIRCULAR" in pdf.text and pdf.pages == 3
    rec = a.build(c, pdf, "sha", "key")
    assert rec.ref_norm == "SEBI HO/17/11/12(2)2026-DDHS-POD1/I/22420/2026"
    assert rec.source == "sebi_master_circ" and rec.tier == 1 and rec.status == "in_force"


def test_sebi_backfill_chunks_are_quarterly_form_posts():
    chunks = list(sebi.SebiMasterCirculars().listing_urls(date(2026, 1, 1), backfill=True))
    first_key, url, kw = chunks[0]
    assert url.endswith("getnewslistinfo.jsp")
    assert kw["form"]["fromDate"] == "01-01-2026" and kw["form"]["ssid"] == "6"
    assert first_key == "2026-01-01:0"


def test_sebi_circular_backfill_is_backfill_only():
    assert list(sebi.SebiCircularsBackfill().listing_urls(None, backfill=False)) == []


# ---- RBI ------------------------------------------------------------------------------------------
def test_rbi_fema_listing():
    rows = rbi.RbiFema().parse_listing(read("rbi/rbi_fema.html"), "")
    assert len(rows) >= 15
    top = rows[0]
    assert top.title.startswith("Foreign Exchange Management (Debt Instruments) (Fifth Amendment)")
    assert top.issue_date == date(2026, 12, 8)
    assert top.ref_raw == "No. FEMA.396(5)/2026-RB"
    assert top.pdf_url.startswith("https://rbidocs.rbi.org.in/") and top.meta["rbi_id"] == 13780
    rec = rbi.RbiFema().build(top, None, None, None)
    assert rec.ref_norm == "FEMA 396(5)/2026-RB"


def test_rbi_fema_number_without_year_falls_back_to_noref_without_pdf():
    rows = rbi.RbiFema().parse_listing(read("rbi/rbi_fema.html"), "")
    r = next(x for x in rows if x.ref_raw == "Notification No. FEMA 23(R)")
    rec = rbi.RbiFema().build(r, None, None, None)
    assert rec.ref_norm.startswith("NOREF:rbi_fema:2026-11-03:")


def test_rbi_fema_year_postback_2022():
    rows = rbi.RbiFema().parse_listing(read("rbi/rbi_fema_2022.html"), "")
    assert rows and all(r.issue_date.year == 2022 for r in rows if r.issue_date)
    assert any("400/2022-RB" in (r.ref_raw or "") for r in rows)


def test_rbi_backfill_chunks_use_postback():
    chunks = list(rbi.RbiFema().listing_urls(date(2022, 8, 22), backfill=True))
    assert chunks[0] == ("2022", rbi.WWW + "Bs_FemaNotifications.aspx", {"aspnet": {"hdnYear": "2022", "hdnMonth": "0"}})


def test_rbi_md_snapshot_text_and_updated_as_on():
    from raas_compliance.textx import html_text
    a = rbi.RbiMasterDirections()
    t = a.snapshot_targets()[0]
    x = html_text(read("rbi/rbi_md_oi.html"), t.selector)
    assert "FED Master Direction No.15/2024-25" in x.text
    assert a.updated_as_on(x.text) == date(2026, 4, 1)
    rec = a.build(Candidate(url=t.url, title=t.title, ref_raw=t.ref_raw), None, None, None)
    assert rec.ref_norm == "RBI FED MD 15/2024-25"


def test_rbi_faq_updated_as_on():
    from raas_compliance.textx import html_text
    x = html_text(read("rbi/rbi_faq146.html"))
    assert rbi.RbiFaqs().updated_as_on(x.text) == date(2024, 8, 28)


# ---- DEA, IFSCA, FIU-IND ----------------------------------------------------------------------------
def test_dea_listing():
    rows = gov.DeaGazette().parse_listing(read("gov/dea_sorted.html"), "")
    assert len(rows) >= 10
    assert all(r.pdf_url and r.pdf_url.endswith(".pdf") for r in rows)
    assert rows[0].issue_date is not None
    assert rows[0].issue_date >= rows[-1].issue_date


def test_ifsca_feed_keeps_rule_making_types_only():
    rows = gov.Ifsca().parse_listing(read("gov/ifsca.html"), "")
    types = {r.meta["ifsca_type"] for r in rows}
    assert "Tender" not in types and "Career" not in types
    assert {"Circular", "Regulation", "Public Consultation"} <= types
    top = rows[0]
    assert top.issue_date == date(2026, 12, 4) and top.doc_type == "draft_consultation"
    assert " " not in top.url


def test_ifsca_detail_pdf_link():
    pdf = gov.ifsca_pdf(read("gov/ifsca_circ_detail.html"))
    assert pdf.startswith("https://ifsca.gov.in/CommonDirect/GetFileView?id=") and pdf.endswith(".pdf")


def test_fiu_downloads_and_orders():
    a = gov.FiuInd()
    dl = [c for c in a.parse_listing(read("gov/fiu_downloads.html"), gov.FIU + "Downloads/Downloads.html") if a.keep(c)]
    vda = next(c for c in dl if "VDA08012026" in c.pdf_url)
    assert vda.issue_date == date(2026, 1, 8)
    assert vda.pdf_url == "https://fiuindia.gov.in/pdfs/downloads/VDA08012026.pdf"
    orders = a.parse_listing(read("gov/fiu_orders.html"), gov.FIU + "Compliance_Orders/orders.html")
    k = orders[0]
    assert k.issue_date == date(2026, 11, 12)
    assert a.build(k, None, None, None).ref_norm == "FIU-IND ORDER 11/2026"


def test_fiu_drops_tenders_and_vacancies():
    a = gov.FiuInd()
    wn = a.parse_listing(read("gov/fiu_whatsnew.html"), gov.FIU + "misc/archive.html")
    kept = [c for c in wn if a.keep(c)]
    assert len(kept) < len(wn)
    assert not any("Tender" in c.title for c in kept)
