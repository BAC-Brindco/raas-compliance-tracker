"""Enforcement Directorate press releases on a recorded fixture (rule 10). No network."""
from datetime import date
from pathlib import Path

import pytest

from raas_compliance.adapters import ed
from raas_compliance.adapters.base import HealthRule

FX = Path(__file__).parent / "fixtures" / "ed"


def rows():
    return ed.EdPress().parse_listing((FX / "ed_press_sample.json").read_bytes(), ed.ED_API)


def test_ed_listing_parses_newest_first():
    r = rows()
    assert len(r) == 11
    assert r[0].meta["ed_id"] == 4741 and r[0].issue_date == date(2026, 11, 30)
    assert r[0].title.startswith("ED, Bengaluru has conducted searches at 4 premises")
    assert r[0].pdf_url.startswith("https://enforcementdirectorate.gov.in/media/press-release-documents/")
    assert " " not in r[0].pdf_url and r[0].pdf_url.endswith(".pdf")
    assert all(r[i].issue_date >= r[i + 1].issue_date for i in range(len(r) - 1))


def test_ed_keep_fema_and_themed_pmla_only():
    a = ed.EdPress()
    kept = {c.meta["ed_id"] for c in rows() if a.keep(c)}
    assert {4741, 4669, 4611, 4559, 4457, 4189} <= kept      # FEMA
    assert {4626, 4581, 4228} <= kept                        # hawala, crypto, virtual digital assets (PMLA)
    assert 4668 not in kept                                  # PMLA land-compensation scam, no theme
    assert 4462 in kept                                      # cross-border cooperation meeting (theme word)


def test_ed_numberless_key():
    a = ed.EdPress()
    c = next(x for x in rows() if x.meta["ed_id"] == 4457)    # cites "u/s 15 of FEMA", no number of its own
    rec = a.build(c, None, None, None)
    assert rec.ref_norm.startswith("NOREF:ed_press:2026-09-25:")
    assert rec.source == "ed_press" and rec.tier == 3 and rec.doc_type == "press_release"


def test_ed_contract():
    a = ed.EdPress()
    assert list(a.listing_urls(None, backfill=False))[0][1] == ed.ED_API
    assert a.phase == "D" and isinstance(a.health, HealthRule) and a.health.min_items >= 1
    assert not a.keep(ed.Candidate(url="u", title="FEMA search", issue_date=date(2022, 6, 1)))
    with pytest.raises(ValueError):
        a.parse_listing(b'{"Message": "error"}', ed.ED_API)
