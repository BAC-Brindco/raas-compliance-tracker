"""Parse tests for the depository and AMFI adapters on recorded fixtures (rule 10). No network."""
from datetime import date
from pathlib import Path

from raas_compliance.adapters import depositories as dp
from raas_compliance.adapters.base import Adapter, Candidate, HealthRule

FX = Path(__file__).parent / "fixtures" / "depositories"
DP_URL = dp.NSDL_API + "?type=participant-circular-dp&limit=50&page=0&search=Policy"
MC_URL = dp.NSDL_API + "?type=master-circular&limit=20&page=0"


def read(p: str) -> bytes:
    return (FX / p).read_bytes()


def test_declarations():
    ids = set()
    for cls in dp.ADAPTERS:
        a = cls()
        assert isinstance(a, Adapter) and a.phase == "D" and a.hosts and a.entity_type == ("ALL",)
        assert isinstance(a.health, HealthRule) and a.health.stale_after_days and a.health.min_items >= 1
        ids.add(a.id)
    assert ids == {"nsdl_circ", "cdsl_comm", "amfi_circ"}
    assert (dp.NsdlCirculars.tier, dp.CdslCommuniques.tier, dp.AmfiCirculars.tier) == (2, 2, 3)


# ---- NSDL ------------------------------------------------------------------------------------------
def test_nsdl_ref_from_title_forms():
    assert dp.nsdl_ref_from_title("2026-0191-Policy-Mandatory Capture of TM ID") == "NSDL/POLICY/2026/0191"
    assert dp.nsdl_ref_from_title("2026-0133 -Policy - Amendment to NSDL Bye Laws") == "NSDL/POLICY/2026/0133"
    assert dp.nsdl_ref_from_title("2026-0010-SPEED-e-Policy- Availability") == "NSDL/SPEED-e/POLICY/2026/0010"
    assert dp.nsdl_ref_from_title("2022-0003-Policy-DDP-Modification in the Operational Guidelines") == \
        "NSDL/POLICY/DDP/2022/0003"
    assert dp.nsdl_ref_from_title("2026-191-Tender Offer-Zee Entertainment Enterprises Limited") is None
    assert dp.nsdl_ref_from_title("Circular nos 2026-2965 to 2026-2977") is None
    # single-word series agree with refs.normalise
    assert dp.nsdl_norm("NSDL/POLICY/2026/0191") == "NSDL/POLICY/2026/191"
    assert dp.nsdl_norm("NSDL/SPEED-e/POLICY/2026/0010") == "NSDL/SPEED-E/POLICY/2026/10"
    assert dp.nsdl_norm("NSDL/POLICY/DDP/2022/0003") == "NSDL/POLICY/DDP/2022/3"


def test_nsdl_latest_listing_keeps_policy_circulars_only():
    a = dp.NsdlCirculars()
    rows = a.parse_listing(read("nsdl_dp_latest.json"), DP_URL)
    assert len(rows) == 50
    kept = [c for c in rows if a.keep(c)]
    assert len(kept) == 14
    assert not any("Tender offer for" in c.title or c.title.startswith("Circular nos") for c in kept)
    assert all(c.pdf_url and c.pdf_url.endswith(".pdf") for c in kept)
    top = kept[0]
    assert top.issue_date == date(2026, 12, 3)
    assert top.title.startswith("SEBI circular on Technology Governance framework")
    assert a.build(top, None, None, None).ref_norm == "NSDL/POLICY/2026/194"
    # a policy circular about tender offers is still kept
    assert any(a.ref_for(c)[0] == "NSDL/POLICY/2026/191" for c in kept)
    # the annexure zip that repeats 2026-0190 is not
    assert sum(a.ref_for(c)[0] == "NSDL/POLICY/2026/190" for c in kept) == 1


def test_nsdl_policy_search_page_and_speed_e_series():
    a = dp.NsdlCirculars()
    rows = [c for c in a.parse_listing(read("nsdl_dp_policy_2026.json"), DP_URL) if a.keep(c)]
    assert len(rows) >= 35
    refs_ = [a.ref_for(c)[0] for c in rows]
    assert len(set(refs_)) == len(refs_)
    assert all(r.startswith("NSDL/") for r in refs_)
    assert "NSDL/SPEED-E/POLICY/2026/10" in refs_


def test_nsdl_master_circular():
    a = dp.NsdlCirculars()
    rows = [c for c in a.parse_listing(read("nsdl_master.json"), MC_URL) if a.keep(c)]
    assert len(rows) == 3 >= a.health.min_items          # the zips of annexures are dropped
    by_year = {c.meta["mc_year"]: c for c in rows}
    assert set(by_year) == {2024, 2025, 2026}
    rec = a.build(by_year[2026], None, None, None)
    assert rec.doc_type == "master_circular" and rec.ref_norm == "NSDL MASTER CIRCULAR PARTICIPANTS/2026"
    assert rec.pdf_url.endswith("Master_circular_to_participants_march_2026.pdf")


def test_nsdl_pdf_printed_ref_wins_over_cited_refs():
    a = dp.NsdlCirculars()
    c = next(x for x in a.parse_listing(read("nsdl_dp_policy_2026.json"), DP_URL)
             if x.ref_raw == "NSDL/SPEED-e/POLICY/2026/0010")
    assert a.detail_url(c) == c.pdf_url and a.detail_expect(c) == "pdf"
    d = a.parse_detail(read("nsdl_speede_2026_0010.pdf"), c, "application/pdf")
    assert d.pages == 1 and d.ref_raw == "NSDL/SPEED-e/POLICY/2026/0010"
    assert "NSDL/POLICY/2026/0176" in d.text                  # cited, must not become the key
    rec = a.build(c, d, "sha", "key")
    assert rec.ref_norm == "NSDL/SPEED-E/POLICY/2026/10" and rec.aliases == []
    assert rec.source == "nsdl_circ" and rec.tier == 2 and rec.status == "in_force"
    # no number in the title: the printed number on the PDF is used, not a cited one
    bare = Candidate(url=c.url, title="Availability of SPEED-e facility", issue_date=c.issue_date, pdf_url=c.pdf_url,
                     meta={"extension": "pdf"})
    assert a.ref_for(bare, d)[0] == "NSDL/SPEED-E/POLICY/2026/10"


def test_nsdl_listing_urls():
    a = dp.NsdlCirculars()
    daily = list(a.listing_urls(None, backfill=False))
    assert [k for k, _, _ in daily] == ["mc", "dp"]
    assert "page=0" in daily[1][1] and "search=Policy" in daily[1][1]
    chunks = list(a.listing_urls(None, backfill=True))
    keys = [k for k, _, _ in chunks]
    assert keys[0] == "mc" and keys[1] == "dp:2022:0" and f"dp:{date.today().year}:4" in keys
    assert len(keys) == len(set(keys))
    assert "year=2022" in chunks[1][1] and "limit=100" in chunks[1][1]


# ---- CDSL ------------------------------------------------------------------------------------------
def test_cdsl_listing():
    a = dp.CdslCommuniques()
    rows = a.parse_listing(read("cdsl_communique.html"), dp.CDSL)
    assert len(rows) == 86
    top = rows[0]
    assert top.ref_raw == "DP2026-857" and top.issue_date == date(2026, 12, 8) and top.department == "Admission Cell"
    assert top.url == "https://www.cdslindia.com/eservices/Publications/DownloadFile?eventID=DP2026-857&method=communique"
    kept = [c for c in rows if a.keep(c)]
    assert len(kept) >= a.health.min_items
    assert not any(c.title.startswith(("DETAILS OF SECURITIES ADMITTED", "DETAILS OF CHANGE OF RTA")) for c in kept)
    assert not any(c.issue_date < date(2022, 8, 22) for c in kept)
    k = next(c for c in kept if c.ref_raw == "DP2026-852")
    assert k.title.startswith("SEBI CIR - REVIEW OF FRAMEWORK") and k.department == "Operations"
    assert a.build(k, None, None, None).ref_norm == "CDSL DP2026-852"


def test_cdsl_number_repairs():
    assert dp.cdsl_number("DP2026-843", date(2026, 12, 2)) == "DP2026-843"
    assert dp.cdsl_number("DP2026/20", date(2026, 1, 9)) == "DP2026-20"
    assert dp.cdsl_number("DP202-658", date(2025, 9, 30)) == "DP2025-658"
    assert dp.cdsl_number("DP202-658", date(2019, 9, 30)) is None
    assert dp.cdsl_number("DP34", date(1999, 2, 4)) is None
    a = dp.CdslCommuniques()
    rows = {c.meta["cdsl_no"]: c for c in a.parse_listing(read("cdsl_communique.html"), dp.CDSL)}
    assert a.ref_for(rows["DP202-658"])[0] == "CDSL DP2025-658"
    assert a.ref_for(rows["DP2022/427"])[0] == "CDSL DP2022-427"
    assert a.ref_for(rows["DP34"])[0].startswith("NOREF:cdsl_comm:1999-02-04:")


def test_cdsl_pdf_detail_and_long_ref_alias():
    a = dp.CdslCommuniques()
    c = next(x for x in a.parse_listing(read("cdsl_communique.html"), dp.CDSL) if x.ref_raw == "DP2026-843")
    assert a.detail_url(c) == c.url and a.detail_expect(c) == "pdf"
    d = a.parse_detail(read("cdsl_dp2026_843_p1.pdf"), c, "application/octet-stream")
    assert d.pages == 1 and "COMMUNIQU" in d.text
    rec = a.build(c, d, "sha", "key")
    assert rec.ref_norm == "CDSL DP2026-843"
    assert rec.aliases == ["CDSL/OPS/DP/POLCY/2026/843"]
    assert rec.source == "cdsl_comm" and rec.doc_type == "communique"


# ---- AMFI ------------------------------------------------------------------------------------------
def test_amfi_ref_forms():
    assert dp.amfi_ref("135/ BP/ 123/ 2025-26") == "AMFI/135/BP/123/2025-26"
    assert dp.amfi_ref("135/BP/ 110 /2023-24") == "AMFI/135/BP/110/2023-24"
    assert dp.amfi_ref("35P/ MEM-COR/ 42/ 2023-24") == "AMFI/35P/MEM-COR/42/2023-24"
    assert dp.amfi_ref("AMFI BP Cir/112-b/2025-26") == "AMFI/135/BP/112-b/2025-26"
    assert dp.amfi_ref("Email") is None


def test_amfi_listing_both_tabs():
    a = dp.AmfiCirculars()
    rows = a.parse_listing(read("amfi_circulars.html"), dp.AMFI)
    assert len(rows) == 153
    assert {c.department for c in rows} == set(dp._TABS.values())
    kept = [c for c in rows if a.keep(c)]
    assert len(kept) >= a.health.min_items
    top = kept[0]
    assert top.issue_date == date(2026, 3, 12)
    assert top.title == "Implementation of Revised Framework for GST on Distributor Commission Payments"
    assert top.pdf_url == "https://www.amfiindia.com/uploads/CU_173_AMFI_135_BP_123_2025_26_2ede6e541a.pdf"
    rec = a.build(top, None, None, None)
    assert rec.ref_norm == "AMFI/135/BP/123/2025-26" and rec.tier == 3 and rec.doc_type == "best_practice_guideline"
    norms = [a.ref_for(c)[0] for c in kept]
    assert len(set(norms)) == len(norms)
    assert "AMFI/135/BP/112-B/2025-26" in norms and "AMFI/135/BP/112-A/2025-26" in norms
    sebi_tab = [c for c in rows if c.department.endswith("SEBI Circular")]
    big = next(c for c in sebi_tab if c.issue_date == date(2024, 1, 31))
    assert len(big.meta["attachments"]) == 14 and " " not in big.pdf_url


def test_amfi_scanned_pdf_detail():
    a = dp.AmfiCirculars()
    top = a.parse_listing(read("amfi_circulars.html"), dp.AMFI)[0]
    d = a.parse_detail(read("amfi_cu173_p1.pdf"), top, "application/pdf")
    assert d.pages == 1                           # scan without a text layer: text is empty, ref comes from the listing
    assert a.build(top, d, "sha", "key").ref_norm == "AMFI/135/BP/123/2025-26"


def test_amfi_and_cdsl_backfill_is_the_single_page():
    assert list(dp.AmfiCirculars().listing_urls(None, True)) == [("all", dp.AMFI, {})]
    assert list(dp.CdslCommuniques().listing_urls(None, True)) == [("all", dp.CDSL, {})]
