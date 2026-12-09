"""Exchange adapters (Phase D) on recorded fixtures (rule 10). No network."""
from datetime import date
from pathlib import Path

import pytest

from raas_compliance import refs
from raas_compliance.adapters import exchanges as ex
from raas_compliance.adapters.base import Adapter, HealthRule

FX = Path(__file__).parent / "fixtures" / "exchanges"


def read(p: str) -> bytes:
    return (FX / p).read_bytes()


@pytest.mark.parametrize("cls", ex.ADAPTERS)
def test_every_adapter_declares_contract(cls):
    a = cls()
    assert isinstance(a, Adapter) and a.phase == "D"
    assert a.id and a.tier in (1, 2, 3) and a.issuer and a.doc_type and a.hosts
    assert isinstance(a.health, HealthRule) and a.health.stale_after_days and a.health.min_items >= 1
    assert a.id in {"nse_circ", "nse_master_circ", "nseix_circ", "indiainx_circ"}


def test_no_mcx_or_ncdex_adapter():
    # MCX and MCXCCL robots.txt disallow every path for all agents but Googlebot; NCDEX is dropped.
    assert not any(c.issuer.startswith(("MCX", "NCDEX")) for c in ex.ADAPTERS)


# ---- NSE -------------------------------------------------------------------------------------------
def test_nse_json_listing_merges_departments_and_builds_archive_urls():
    a = ex.NseCirculars()
    rows = a.parse_listing(read("nse_circulars.json"), "")
    assert len(rows) == 151                       # 183 department rows, one per circular after merging
    top = rows[0]
    assert top.ref_raw == "NSE/CMPT/77842" and top.meta["display_no"] == "NCL/CMPT/77842"
    assert top.issue_date == date(2026, 12, 9)
    assert top.pdf_url == "https://nsearchives.nseindia.com/content/circulars/CMPT77842.pdf"
    multi = next(c for c in rows if c.ref_raw == "NSE/CMPT/77819")
    assert len(multi.meta["departments"]) == 6 and "Commodity Derivatives" in multi.department
    assert len({c.ref_raw for c in rows}) == len(rows)


def test_nse_keep_drops_per_security_notices_only():
    a = ex.NseCirculars()
    rows = a.parse_listing(read("nse_circulars.json"), "")
    kept = {c.ref_raw: c.title for c in rows if a.keep(c)}
    titles = " | ".join(kept.values())
    assert "Listing of Equity Shares" not in titles and "Early Pay-in" not in titles
    assert "NSE MF Invest Platform" not in titles and "Mock trading" not in titles
    for ref in ("NSE/ISC/77787", "NSE/ISC/77713", "NSE/COM/77704", "NSE/MSD/77699", "NSE/CMPT/77774"):
        assert ref in kept                        # KYC, UAPA, FPI in commodities, member systems, clearing


def test_nse_member_only_tag_and_asset_class():
    a = ex.NseCirculars()
    rows = {c.ref_raw: c for c in a.parse_listing(read("nse_circulars.json"), "")}
    msd = a.build(rows["NSE/MSD/77699"], None, None, None)
    assert msd.entity_type == ["MEMBER"] and msd.ref_norm == "NSE/MSD/77699"
    com = a.build(rows["NSE/COM/77640"], None, None, None)
    assert com.entity_type == ["ALL", "MEMBER"] and com.asset_class == ["COMMODITY"]


def test_nse_2022_window_has_zip_circulars_and_duplicates():
    rows = ex.NseCirculars().parse_listing(read("nse_circulars_2022_first40.json"), "")
    assert len(rows) == 34
    z = next(c for c in rows if c.ref_raw == "NSE/CML/53789")
    assert z.pdf_url.endswith("CML53789.zip") and z.meta["departments"] == ["Emerge", "Listing"]
    assert ex.NseCirculars().detail_expect(z) == "any"


def test_nse_pdf_detail_reads_both_numbers():
    a = ex.NseCirculars()
    c = a.parse_listing(read("nse_circulars.json"), "")[0]
    assert a.detail_url(c) == c.pdf_url and a.detail_expect(c) == "pdf"
    d = a.parse_detail(read("nse_CMPT77842_p1.pdf"), c, "application/pdf")
    assert d.pages == 1 and "Early Pay-in" in d.text
    assert d.meta == {"circular_ref_no": "0430/2026", "download_ref_no": "NCL/CMPT/77842"}
    rec = a.build(c, d, "sha", "key")
    assert rec.ref_norm == "NSE/CMPT/77842" and rec.source == "nse_circ" and rec.tier == 1
    assert rec.meta["circular_ref_no"] == "0430/2026"


def test_nse_listing_urls_daily_and_backfill():
    a = ex.NseCirculars()
    (key, url, kw), = list(a.listing_urls(date(2026, 12, 8), backfill=False))
    assert key == "latest" and url.startswith(ex.NSE_API.split("?")[0]) and kw == {}
    chunks = list(a.listing_urls(None, backfill=True))
    assert chunks[0][0] == "2022-08-22:2022-09-21"
    assert chunks[0][1].endswith("fromDate=22-08-2022&toDate=21-09-2022")
    assert len({k for k, _, _ in chunks}) == len(chunks)


def test_nse_master_circulars():
    a = ex.NseMasterCirculars()
    rows = a.parse_listing(read("nse_master_table.html"), "")
    assert len(rows) == 26
    ncl = next(c for c in rows if c.meta["display_no"] == "NCL/CMPL/74024")
    rec = a.build(ncl, None, None, None)
    assert rec.ref_norm == "NSE/CMPL/74024" and rec.entity_type == ["MEMBER"] and rec.doc_type == "master_circular"
    lc = rows[-1]                                 # NSE/CML/2026/10 is not an NSE/<DEPT>/<N> ref
    assert lc.ref_raw is None and a.build(lc, None, None, None).ref_norm.startswith("NOREF:nse_master_circ:2026-04-30:")
    assert all(a.keep(c) for c in rows)


# ---- NSE IX ----------------------------------------------------------------------------------------
def test_nseix_listing_and_refs():
    a = ex.NseIxCirculars()
    rows = a.parse_listing(read("nseix_circulars.json"), "")
    assert len(rows) == 69
    top = rows[0]
    assert top.ref_raw == "NSEIFSC/TRADE/2892" and top.issue_date == date(2026, 12, 8)
    assert top.pdf_url == "https://www.nseix.com/api/content/circulars/NSEIFSC_TRADE_2892.pdf"
    assert a.build(top, None, None, None).ref_norm == "NSEIX NSEIFSC/TRADE/2892"
    old = a.parse_listing(read("nseix_circulars_2022.json"), "")
    assert len(old) == 133 and old[-1].issue_date == date(2022, 8, 23)
    assert a.build(old[0], None, None, None).ref_norm == "NSEIX NICCL/RMS/554"


def test_nseix_pdf_and_zip_detail():
    a = ex.NseIxCirculars()
    rows = a.parse_listing(read("nseix_circulars.json"), "")
    d = a.parse_detail(read("nseix_TRADE_2892_p1.pdf"), rows[0], "application/pdf")
    assert d.meta["circular_ref_no"] == "379/2026" and "India Infrastructure Finance" in d.text
    z = rows[1]
    assert a.detail_expect(z) == "any"
    dz = a.parse_detail(read("nseix_REG_2891_trimmed.zip"), z, "application/zip")
    assert dz.meta["zip"] and dz.meta["download_ref_no"] == "NSEIFSC/REG/2891"   # picked by name, not first member
    rec = a.build(z, dz, None, None)
    assert rec.ref_norm == "NSEIX NSEIFSC/REG/2891" and rec.entity_type == ["GIFT", "LRS"] and rec.tier == 2


def test_nseix_backfill_chunks():
    chunks = list(ex.NseIxCirculars().listing_urls(date(2026, 10, 1), backfill=True))
    assert chunks[0][1].endswith("fromdate=01-10-2026&todate=31-10-2026")


# ---- India INX -------------------------------------------------------------------------------------
def test_inx_listing():
    a = ex.IndiaInxCirculars()
    rows = a.parse_listing(read("inx_circulars.html"), ex.INX)
    assert len(rows) == 10
    c = rows[1]
    assert c.ref_raw == "20261207-1" and c.issue_date == date(2026, 12, 7)
    assert c.pdf_url == "https://www.indiainx.com/circulars/20261207-1/20261207-1.pdf"   # backslash fixed
    assert c.meta["category"] == "Regulatory and Compliance"
    rec = a.build(c, None, None, None)
    assert rec.ref_norm == "INX 20261207-1" and rec.tier == 3 and rec.entity_type == ["GIFT", "LRS"]


def test_inx_period_postback_page_and_chunks():
    a = ex.IndiaInxCirculars()
    rows = a.parse_listing(read("inx_period_2022-08-22_2022-09-30.html"), ex.INX)
    assert len(rows) == 10 and rows[0].issue_date == date(2022, 9, 30) and rows[-1].issue_date == date(2022, 9, 13)
    assert rows[0].meta["inx_window_full"]                   # 10 rows with Next enabled: window too wide
    key, url, kw = next(iter(a.listing_urls(None, backfill=True)))
    assert key == "2022-08-22:2022-08-25" and url == ex.INX
    f = kw["aspnet"]
    assert f["ctl00$ContentPlaceHolder1$optradio"] == "rbPeriod"
    assert f["ctl00$ContentPlaceHolder1$txtstartdate"] == "22/08/2022"


def test_inx_pdf_detail():
    a = ex.IndiaInxCirculars()
    c = a.parse_listing(read("inx_circulars.html"), ex.INX)[1]
    d = a.parse_detail(read("inx_20261207-1_p1.pdf"), c, "application/pdf")
    assert d.pages == 1 and "20261207-1" in d.text


def test_refs_assumptions_hold():
    # The ref strings the adapters hand to refs.normalise are accepted as they are.
    assert refs.normalise("NSE/CMPT/77842", issuer="NSE") == "NSE/CMPT/77842"
    # year-then-number master circular refs are no longer truncated to NSE/CML/2026 (refs.py lookahead)
    assert refs.normalise("NSE/CML/2026/10", issuer="NSE") is None
    assert refs.normalise("NCL/CMPT/73996") == "NSE/CMPT/73996"
