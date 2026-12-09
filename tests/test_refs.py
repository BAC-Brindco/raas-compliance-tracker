from datetime import date

import pytest

from raas_compliance import refs

CASES = [
    # (raw, issuer, when, expected)
    ("SEBI/HO/MRD/MRD-PoD-3/P/CIR/2026/012", None, None, "SEBI/HO/MRD/MRD-POD-3/P/CIR/2026/12"),
    ("SEBI / HO / MRD / MRD-PoD-3 / P / CIR / 2026 / 12", None, None, "SEBI/HO/MRD/MRD-POD-3/P/CIR/2026/12"),
    ("SEBI/LAD-NRO/GN/2026/291", None, None, "SEBI/LAD-NRO/GN/2026/291"),
    ("HO/17/11/12(2)2026-DDHS-POD1/I/22420/2026", None, None, "SEBI HO/17/11/12(2)2026-DDHS-POD1/I/22420/2026"),
    ("No. FEMA.396(5)/2026-RB", None, None, "FEMA 396(5)/2026-RB"),
    ("Notification No. FEMA 23(R)/(1)/2026-RB", None, None, "FEMA 23(R)(1)/2026-RB"),
    ("Notification No. FEMA 5(R)(6)/2026-RB", None, None, "FEMA 5(R)(6)/2026-RB"),
    ("FEMA 401/2026-RB", None, None, "FEMA 401/2026-RB"),
    ("FEMA 8 (R)/2026-RB", None, None, "FEMA 8(R)/2026-RB"),
    ("FED Master Direction No.15/2024-25", None, None, "RBI FED MD 15/2024-25"),
    ("Master Direction No. 7/2015-16", None, None, "RBI FED MD 7/2015-16"),
    ("RBI/2026-27/045", None, None, "RBI/2026-27/45"),
    ("RBI/FED/2024-25/121", None, None, "RBI/FED/2024-25/121"),
    ("A.P. (DIR Series) Circular No. 09", None, date(2026, 5, 6), "RBI AP DIR 9/2026-27"),
    ("A.P. (DIR Series) Circular No. 19", None, date(2026, 1, 12), "RBI AP DIR 19/2025-26"),
    ("Press Release: 2026-2027/1638", None, None, "RBI PR 2026-2027/1638"),
    ("G.S.R. 646(E)", None, date(2022, 8, 22), "GSR 646(E)/2022"),
    ("S.O. 3713 (E)", None, date(2026, 3, 1), "SO 3713(E)/2026"),
    ("CG-DL-E-07012026-268431", None, None, "CG-DL-E-07012026-268431"),
    ("NSE/CMTR/071234", None, None, "NSE/CMTR/71234"),
    ("MCX/TECH/123/2026", None, None, "MCX/TECH/123/2026"),
    ("NSDL/POLICY/2026/0123", None, None, "NSDL/POLICY/2026/123"),
    ("FR Doc. 2026-21786", None, None, "FR 2026-21786"),
    ("Release No. 34-101234", None, None, "SEC 34-101234"),
    ("Rev. Proc. 2026-5", None, None, "IRS REV PROC 2026-5"),
    ("Notice 2026-12", None, None, "IRS NOTICE 2026-12"),
    ("Bill No. 182 of 2025", None, None, "BILL 182/2025"),
    ("PRID=2201234", None, None, "PIB PRID 2201234"),
    ("Order in original No. 11/DIR/FIU-IND/2026", None, None, "FIU-IND ORDER 11/2026"),
    ("20261208-12", "BSE", None, "BSE 20261208-12"),
    ("PR No. 05/2026", "SEBI", None, "SEBI PR 5/2026"),
    ("Circular No. 12/2026", "CBDT", None, "CBDT CIRCULAR 12/2026"),
    ("Notification No. 045/2026", "CBDT", None, "CBDT NOTIFICATION 45/2026"),
    ("General Circular No. 01/2026", "MCA", None, "MCA GC 1/2026"),
]


@pytest.mark.parametrize("raw,issuer,when,expected", CASES)
def test_normalise(raw, issuer, when, expected):
    assert refs.normalise(raw, issuer=issuer, when=when) == expected


def test_issuer_scoped_forms_need_the_issuer():
    assert refs.normalise("Circular No. 12/2026") is None
    assert refs.normalise("20261208-12") is None


def test_unknown_is_none():
    assert refs.normalise("Notification No. FEMA 23(R)") is None
    assert refs.normalise("") is None


def test_dash_variants_and_case_fold_to_one_key():
    a = refs.normalise("sebi/ho/mrd/mrd\N{EN DASH}pod\N{NON-BREAKING HYPHEN}3/p/cir/2026/12")
    assert a == "SEBI/HO/MRD/MRD-POD-3/P/CIR/2026/12"


def test_find_refs_in_text_with_fy_from_context():
    text = ("RBI/2025-26/180 A.P. (DIR Series) Circular No. 19 dated January 12, 2026. "
            "This supersedes Notification No. FEMA 8/2000-RB and G.S.R. 646(E).")
    found = refs.find_refs(text, when=date(2026, 1, 12))
    norms = [f.norm for f in found]
    assert norms == ["RBI/2025-26/180", "RBI AP DIR 19/2025-26", "FEMA 8/2000-RB", "GSR 646(E)/2026"]
    assert found[1].raw.startswith("A.P. (DIR Series)")


def test_ap_dir_without_any_year_is_skipped():
    assert refs.find_refs("A.P. (DIR Series) Circular No. 4") == []


def test_noref_key():
    k = refs.noref_key("sebi_guidance", date(2026, 3, 1), "FAQs on  Mutual Funds\N{EM DASH} Part 1")
    assert k.startswith("NOREF:sebi_guidance:2026-03-01:")
    assert k == refs.noref_key("sebi_guidance", date(2026, 3, 1), "faqs on mutual funds part 1")


def test_fy_of():
    assert refs.fy_of(date(2026, 3, 31)) == "2025-26"
    assert refs.fy_of(date(2026, 4, 1)) == "2026-27"


@pytest.mark.parametrize("raw,issuer,expected", [
    ("NCL/CMPT/73996", None, "NSE/CMPT/73996"),
    ("NSDL/SPEED-E/POLICY/2026/10", None, "NSDL/SPEED-E/POLICY/2026/10"),
    ("NSDL/POLICY/DDP/2022/3", None, "NSDL/POLICY/DDP/2022/3"),
    ("135/ BP/ 123/ 2025-26", "AMFI", "AMFI/135/BP/123/2025-26"),
    ("NICCL/CLR/12", None, "NSEIX NICCL/CLR/12"),
    ("20221130-7", "INX", "INX 20221130-7"),
    ("FR Doc. C1-2024-25773", None, "FR C1-2024-25773"),
    ("IR-2026-150", None, "IRS IR-2026-150"),
    ("T.D. 10012", None, "IRS TD 10012"),
    ("REG-123456-24", None, "IRS REG-123456-24"),
    ("Release No. 39-2565", None, "SEC 39-2565"),
])
def test_phase_d_patterns(raw, issuer, expected):
    assert refs.normalise(raw, issuer=issuer) == expected
