"""Offshore book adapters (phase D): parse tests on recorded fixtures (rule 10). No network."""
from datetime import date
from pathlib import Path

import pytest

from raas_compliance.adapters import offshore as o
from raas_compliance.adapters.base import Candidate, HealthRule

FX = Path(__file__).parent / "fixtures" / "offshore"


def read(p: str) -> bytes:
    return (FX / p).read_bytes()


def test_every_adapter_declares_contract():
    ids = [a.id for a in o.ADAPTERS]
    assert ids == ["fedreg_oisp", "ofac_actions", "ofac_sdn", "sec_rules", "irs_guidance", "fatf_pubs"]
    for a in o.ADAPTERS:
        assert a.phase == "D" and a.tier in (1, 3) and a.hosts
        assert isinstance(a.health, HealthRule) and a.health.stale_after_days
        assert "OFFSHORE" in a.entity_type or a.id == "fatf_pubs"
    assert o.IrsGuidance.entity_type == ("LRS", "OFFSHORE") and o.FatfPubs.entity_type == ("ALL",)
    assert o.OfacSdn.kind == "snapshot"


# ---- Federal Register: 31 CFR 850 / Office of Investment Security ---------------------------------------
def test_fedreg_oisp_listing_and_comment_deadline():
    a = o.FedRegOisp()
    rows = a.parse_listing(read("fr_850.json"), "")
    assert len(rows) == 3
    top = rows[0]
    assert top.title == "Outbound Investment Security Program Regulations"
    assert top.issue_date == date(2026, 10, 26) and top.doc_type == "draft_rule"
    rec = a.build(top, None, None, None)
    assert rec.ref_norm == "FR 2026-21786" and rec.status == "draft"
    assert rec.comment_deadline == date(2026, 12, 7)
    assert rec.entity_type == ["OFFSHORE"] and rec.tier == 3
    assert a.detail_url(top).endswith("/2026-21786.html") and a.detail_expect(top) == "html"
    d = a.parse_detail(b"<html><body><p>FR Doc. 2026-21786 Filed 10-23-26</p></body></html>", top, "text/html")
    assert d.comment_deadline == date(2026, 12, 7)


def test_fedreg_agency_listing_keys_corrections_apart():
    a = o.FedRegOisp()
    rows = a.parse_listing(read("fr_ois.json"), "")
    assert len(rows) == 20
    keys = [a.build(c, None, None, None).ref_norm for c in rows]
    assert "FR C1-2024-25773" in keys and "FR 2024-25773" in keys
    assert len(set(keys)) == len(keys)


def test_fedreg_backfill_yearly_chunks_from_floor():
    chunks = list(o.FedRegOisp().listing_urls(None, backfill=True))
    assert chunks[0][0] == "2022"
    assert "conditions[publication_date][gte]=2022-08-22" in chunks[0][1]
    assert "conditions[agencies][]=investment-security-office" in chunks[0][1]
    latest = list(o.FedRegOisp().listing_urls(None, backfill=False))
    assert [k for k, _, _ in latest] == ["cfr850", "ois"]
    assert "conditions[cfr][part]=850" in latest[0][1]


# ---- OFAC -------------------------------------------------------------------------------------------
def test_ofac_recent_actions_listing():
    a = o.OfacActions()
    rows = a.parse_listing(read("ofac_ra.html"), "")
    assert len(rows) == 10
    top = rows[0]
    assert top.url == "https://ofac.treasury.gov/recent-actions/20261208"
    assert top.issue_date == date(2026, 12, 8) and top.title.startswith("Iran-related Designations")
    assert "Sanctions List Updates" in top.meta["categories"]
    assert a.build(top, None, None, None).ref_norm == "OFAC RA 2026-12-08"


def test_ofac_ra_key_suffix_and_detail():
    assert o.ofac_ra_key("20250115_33", None) == "OFAC RA 2025-01-15-33"
    a = o.OfacActions()
    c = a.parse_listing(read("ofac_ra.html"), "")[0]
    d = a.parse_detail(read("ofac_ra_20261208.html"), c, "text/html")
    assert d.meta["release_date"] == "2026-12-08"
    assert d.meta["press_release"].startswith("https://home.treasury.gov/news/press-releases/")
    assert "Specially Designated Nationals List Updates" in d.text


def test_ofac_backfill_pages():
    chunks = list(o.OfacActions().listing_urls(None, backfill=True))
    assert chunks[0] == ("p0", o.OFAC_RA, {})
    assert chunks[1][1].endswith("?page=1") and len(chunks) > 40


def test_ofac_listing_rejects_other_pages():
    with pytest.raises(ValueError):
        o.parse_ofac_actions(b"<html><body>Just a moment...</body></html>")


def test_ofac_sdn_snapshot_publish_date():
    from raas_compliance.textx import html_text
    a = o.OfacSdn()
    t = a.snapshot_targets()[0]
    assert t.url == o.SDN_XML and t.expect == "xml"
    raw = read("sdn_trim.xml")
    assert o.sdn_publish_info(raw) == (date(2026, 12, 8), 19600)
    x = html_text(raw, t.selector)
    assert a.updated_as_on(x.text) == date(2026, 12, 8)      # MM/DD, not the day-first default
    rec = a.build(Candidate(url=t.url, title=t.title), None, None, None)
    assert rec.ref_norm == "OFAC SDN LIST" and rec.tier == 1


# ---- SEC --------------------------------------------------------------------------------------------
def test_sec_rules_from_federal_register_release_numbers():
    a = o.SecRules()
    rows = a.parse_listing(read("fr_sec.json"), "")
    assert len(rows) == 20
    exec_comp = next(c for c in rows if c.title == "Executive Compensation Disclosure Reform")
    rec = a.build(exec_comp, None, None, None)
    assert rec.ref_norm == "SEC 33-11455"
    assert "SEC 34-106873" in rec.aliases and "FR 2026-23555" in rec.aliases
    assert rec.comment_deadline == date(2027, 1, 19) and rec.status == "draft"
    cat = next(c for c in rows if c.meta["fr_doc"] == "2026-23951")
    assert a.build(cat, None, None, None).ref_norm == "SEC 34-106950"
    corr = next(c for c in rows if c.meta["fr_doc"].startswith("C1-"))
    assert a.build(corr, None, None, None).ref_norm == "FR C1-2026-20360"
    assert o.sec_releases(["Release Nos. 33-11438", "34-106345", "39-2565", "IC-36326"]) == \
        ["33-11438", "34-106345", "39-2565", "IC-36326"]


def test_sec_press_rss_drops_enforcement_and_fetches_detail():
    a = o.SecRules()
    rows = a.parse_listing(read("sec_pr.rss"), o.SEC_PR_RSS)
    assert len(rows) == 17
    kept = [c for c in rows if a.keep(c)]
    assert not any("Charges" in c.title for c in kept)
    top = kept[0]
    assert top.issue_date == date(2026, 12, 8) and top.title.startswith("SEC Proposes Amendments")
    rec = a.build(top, None, None, None)
    assert rec.ref_norm == "SEC PR 2026-126" and rec.text
    assert a.detail_url(top) == top.url   # hosts.yaml declares the sec.gov User-Agent for detail fetches too


def test_sec_press_request_declares_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    press = [c for c in o.SecRules().listing_urls(None, backfill=False) if c[0] == "press"][0]
    ua = press[2]["headers"]["User-Agent"]
    assert ua == o.SEC_UA_DEFAULT and "@" not in ua
    monkeypatch.setenv("SEC_USER_AGENT", "Example Org ops")
    press = [c for c in o.SecRules().listing_urls(None, backfill=False) if c[0] == "press"][0]
    assert press[2]["headers"]["User-Agent"] == "Example Org ops"
    assert all(k != "press" for k, _, _ in o.SecRules().listing_urls(None, backfill=True))


def test_sec_listing_rejects_bot_page():
    with pytest.raises(ValueError):
        o.SecRules().parse_listing(b"<html><body>Request Rate Threshold Exceeded</body></html>", o.SEC_PR_RSS)


# ---- IRS --------------------------------------------------------------------------------------------
def test_irs_irb_highlights_and_topic_filter():
    a = o.IrsGuidance()
    url = o.irb_url("2026-50")
    rows = a.parse_listing(read("irs_irb_2026-50_highlights.html"), url)
    assert [c.ref_raw for c in rows] == ["Rev. Rul. 2026-25", "Announcement 2026-22", "Rev. Proc. 2026-37",
                                         "Rev. Rul. 2026-24"]
    kept = [c for c in rows if a.keep(c)]
    assert [c.ref_raw for c in kept] == ["Rev. Proc. 2026-37"]      # information exchange, section 6049
    rp = kept[0]
    assert rp.issue_date == date(2026, 12, 7) and rp.url == url + "#REV-PROC-2026-37"
    assert rp.meta["irb"] == "2026-50" and rp.department == "INCOME TAX"
    assert a.build(rp, None, None, None).ref_norm == "IRS REV PROC 2026-37"
    d = a.parse_detail(read("irs_irb_2026-50_rp-2026-37.html"), rp, "text/html")
    assert d.text.startswith("Rev. Proc. 2026-37") and "information exchange agreement" in d.text


def test_irs_td_and_reg_refs():
    a = o.IrsGuidance()
    rows = a.parse_listing(read("irs_irb_2026-47_highlights.html"), o.irb_url("2026-47"))
    keys = [a.build(c, None, None, None).ref_norm for c in rows]
    assert keys == ["IRS REV RUL 2026-22", "IRS REG-134016-15", "IRS REV RUL 2026-21", "IRS TD 10059"]


def test_irs_newsroom_listing():
    a = o.IrsGuidance()
    rows = a.parse_listing(read("irs_news.html"), o.IRS_NEWS)
    assert len(rows) >= 15
    top = rows[0]
    assert top.ref_raw == "IR-2026-150" and top.issue_date == date(2026, 12, 8)
    assert a.build(top, None, None, None).ref_norm == "IRS IR-2026-150"
    w8 = Candidate(url="x", title="IRS updates Form W-8BEN instructions for nonresident aliens")
    assert a.keep(w8) and not a.keep(Candidate(url="x", title="IRS reminder: Saver's Match begins in 2027"))


def test_irs_irb_numbers_and_backfill():
    assert o.irb_number(date(2026, 12, 9)) == "2026-50"
    assert o.irb_number(date(2022, 8, 22)) == "2022-34"
    chunks = list(o.IrsGuidance().listing_urls(None, backfill=True))
    assert chunks[0] == ("irb-2022-34", "https://www.irs.gov/irb/2022-34_irb", {})
    with pytest.raises(ValueError):
        o.parse_irb(b"<html><body>Access Denied</body></html>", o.irb_url("2026-50"))


# ---- FATF via FinCEN --------------------------------------------------------------------------------
def test_fatf_via_fincen_keeps_plenary_outcomes():
    a = o.FatfPubs()
    rows = a.parse_listing(read("fincen_nr.html"), o.FINCEN_NEWS)
    assert len(rows) == 15
    kept = [c for c in rows if a.keep(c)]
    assert len(kept) == 1
    k = kept[0]
    assert k.issue_date == date(2026, 10, 30) and k.title.startswith("Financial Action Task Force Identifies")
    rec = a.build(k, None, None, None)
    assert rec.ref_norm.startswith("NOREF:fatf_pubs:2026-10-30:")
    d = a.parse_detail(read("fincen_fatf6.html"), k, "text/html")
    assert "Jurisdictions Under Increased Monitoring" in d.text and "Call for Action" in d.text
