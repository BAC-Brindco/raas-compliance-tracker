"""C2 to C6 logic on recorded texts, no network and no database."""
from datetime import date
from pathlib import Path

import httpx

from raas_compliance import matrix, notes, provisions
from raas_compliance.adapters.base import find_comment_deadline
from raas_compliance.house import violations
from raas_compliance.textx import html_text

F = Path(__file__).parent / "fixtures"
FAQ = html_text((F / "rbi/rbi_faq146.html").read_bytes()).text
OI = html_text((F / "rbi/rbi_md_oi.html").read_bytes(), "table.td, .tablebg, #doublescroll").text
TEXTS = {"RBI FAQ 146": (FAQ, "in_force"), "RBI FED MD 15/2024-25": (OI, "in_force")}


def lookup(texts):
    return lambda ref: texts.get(ref)


def ent(t, **kw):
    return {"entity_id": t + "-1", "entity_type": t, "is_member": True, "member_confirmed": False,
            "offshore_route": kw.get("route", "OPI")}


# ---- C5 matrix ---------------------------------------------------------------------------------------
def test_every_configured_anchor_is_in_its_recorded_source():
    for r in matrix.rules():
        for c in r["cite"]:
            assert c["ref"] in TEXTS, c["ref"]
            assert matrix.find_anchor(TEXTS[c["ref"]][0], c["anchor"]), (r["id"], c["anchor"][:50])


def test_fcy_inr_is_hedging_only_with_verbatim_basis():
    cell = matrix.evaluate_cell(ent("LLP"), {"asset_class": "fx_inr"}, matrix.rules(), lookup(TEXTS))
    assert cell["verdict"] == "allowed_with_conditions" and cell["rule_id"] == "fcy-inr-hedging-only"
    assert "Hedging exchange rate risk." in cell["basis_quote"]
    for q in cell["basis_quote"].split("\n"):
        assert " ".join(q.split()) in " ".join(FAQ.split())      # verbatim, whitespace aside
    assert cell["citations"] == ["RBI FAQ 146"] and not violations(cell["conditions"])


def test_lrs_cannot_margin_offshore():
    cell = matrix.evaluate_cell(ent("LRS", route="LRS"), {"asset_class": "global_index"}, matrix.rules(), lookup(TEXTS))
    assert cell["verdict"] == "not_allowed" and "margin calls" in cell["basis_quote"]


def test_missing_or_superseded_source_gives_unknown_not_a_guess():
    cell = matrix.evaluate_cell(ent("LLP"), {"asset_class": "fx_inr"}, matrix.rules(), lookup({}))
    assert cell["verdict"] == "unknown" and "not loaded" in cell["conditions"] and cell["basis_quote"] is None
    gone = {k: (v[0], "superseded") for k, v in TEXTS.items()}
    cell = matrix.evaluate_cell(ent("LLP"), {"asset_class": "fx_inr"}, matrix.rules(), lookup(gone))
    assert cell["verdict"] == "unknown" and "superseded" in cell["conditions"]


def test_changed_wording_gives_unknown():
    edited = {"RBI FAQ 146": (FAQ.replace("Hedging exchange rate risk.", "Any purpose."), "in_force"),
              "RBI FED MD 15/2024-25": TEXTS["RBI FED MD 15/2024-25"]}
    cell = matrix.evaluate_cell(ent("LLP"), {"asset_class": "fx_inr"}, matrix.rules(), lookup(edited))
    assert cell["verdict"] == "unknown" and "anchor not found" in cell["conditions"]


def test_no_rule_and_unsettled_trust_route():
    cell = matrix.evaluate_cell(ent("TRUST", route=None), {"asset_class": "vda"}, matrix.rules(), lookup(TEXTS))
    assert cell["verdict"] == "unknown" and "F-02" in cell["conditions"]


# ---- C4 notes ----------------------------------------------------------------------------------------
def test_says_passages_are_verbatim_with_pages():
    ps = notes.says_passages(FAQ)
    assert ps and all(q in FAQ and p == 1 for q, p in ps)


def test_number_guard_drops_invented_figures_and_keeps_printed_ones():
    g = notes.source_guard(FAQ)
    kept, dropped = notes.guard_text(g, "Margin remittances under LRS are not allowed. The cap is 250000 dollars.")
    assert kept == "Margin remittances under LRS are not allowed." and len(dropped) == 1


def test_trust_action_blocked_until_route_known():
    assert "F-02" in notes.entity_facts_block("TRUST", [{"entity_type": "TRUST", "offshore_route": None}])
    assert notes.entity_facts_block("LLP", [{"entity_type": "LLP", "offshore_route": "OPI"}]) is None


def test_review_refuses_names_and_addresses():
    class NoDb:
        def one(self, *a):
            raise AssertionError("must not reach the database")
    assert "role label" in notes.review(NoDb(), 1, "reviewed", "someone@example.invalid")
    assert "role label" in notes.review(NoDb(), 1, "reviewed", "")


# ---- C2 provisions ---------------------------------------------------------------------------------
def test_provision_citations_found_by_code():
    t = ("in exercise of the powers conferred under section 11(1) of the Securities and Exchange Board of "
         "India Act, 1992 and section 10 (4) of the Foreign Exchange Management Act, 1999")
    got = {p for p, *_ in provisions.cited(t)}
    assert got == {"SEBIA1992:s11(1)", "FEMA1999:s10(4)"}


def test_comment_deadline_extracted():
    t = "Comments on the draft may be sent on or before January 7, 2027 through the portal."
    assert find_comment_deadline(t) == date(2027, 1, 7)


# ---- rule 5 robots handling --------------------------------------------------------------------------
def _http(status, body, ctype="text/plain"):
    from raas_compliance.http import Http
    from raas_compliance.storage import FileStore

    def handler(req):
        return httpx.Response(status, content=body, headers={"content-type": ctype})
    h = Http(FileStore("unused"), gate=None, transport=httpx.MockTransport(handler))
    h.fetcher.client = httpx.Client(transport=httpx.MockTransport(handler))
    h.check_robots = True    # off by default under a mock transport, on here because robots is under test
    return h


def test_robots_waf_block_is_unknown_and_disallowed():
    h = _http(403, b"<html>blocked</html>", "text/html")
    assert h._robots_ok("https://blocked.example/x") is False and "403" in h.robots_reason


def test_robots_unreadable_allowed_only_for_flagged_host():
    from raas_compliance.http import HostRule
    h = _http(418, b"<html>Unauthorised Access</html>", "text/html")
    assert h._robots_ok("https://other.example/x") is False
    h.policy.rules["rbi.example"] = HostRule(robots_unreadable_allow=True)
    assert h._robots_ok("https://rbi.example/x") is True


def test_robots_flagged_host_still_obeys_readable_rules():
    from raas_compliance.http import HostRule
    h = _http(200, b"User-agent: *\nDisallow: /\n")
    h.policy.rules["rbi.example"] = HostRule(robots_unreadable_allow=True)
    assert h._robots_ok("https://rbi.example/x") is False


def test_rbi_hosts_flagged_in_config():
    from raas_compliance.http import HostPolicy
    pol = HostPolicy.load()
    assert all(pol.rule(x).robots_unreadable_allow for x in ("www.rbi.org.in", "rbidocs.rbi.org.in"))
    assert not pol.rule("www.mcxindia.com").robots_unreadable_allow


def test_robots_soft_404_and_404_allow():
    assert _http(200, b"<html>home</html>", "text/html")._robots_ok("https://soft.example/x")
    assert _http(404, b"")._robots_ok("https://none.example/x")


def test_robots_disallow_all_respected():
    h = _http(200, b"User-agent: *\nDisallow: /\nUser-agent: Googlebot\nAllow: /\n")
    assert h._robots_ok("https://mcx.example/circulars") is False


def test_md_snapshot_recorded_page_carries_its_own_number():
    from raas_compliance.adapters.rbi import RbiMasterDirections
    t = [x for x in RbiMasterDirections().snapshot_targets() if x.url.endswith("12710")][0]
    assert "".join(t.must_contain.split()).lower() in "".join(OI.split()).lower()
    assert "".join("FED Master Direction No.18/2015-16".split()).lower() not in "".join(OI.split()).lower()


# ---- F-21 fallback: events_bot archive when the direct fetch fails -----------------------------------
def test_shared_detail_falls_back_to_events_bot_archive():
    import gzip
    from types import SimpleNamespace
    from raas_compliance.adapters.base import Candidate
    from raas_compliance.reuse import SHARED, SharedAdapter, fetch_shared_detail
    from raas_compliance.vendor.events_bot.fetch import FetchError

    page = b"<html><body><p>Foreign Exchange Management notification text</p></body></html>"

    class Http:
        def get(self, url, **kw):
            raise FetchError(url, "http", "418")
        store = SimpleNamespace(put=lambda b: ("sha", "key"))

    class Db:
        def one(self, sql, args):
            return {"sha256": "x", "gz": gzip.compress(page)} if "events_bot_share.documents" in sql else None

    ctx = SimpleNamespace(http=Http(), db=Db())
    c = Candidate(url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1", title="t", issue_date=None,
                  ref_raw=None, doc_type="rbi_notification", meta={})
    d, sha, key = fetch_shared_detail(ctx, SharedAdapter(SHARED["rbi_pr"]), c)
    assert "Foreign Exchange Management" in d.text and d.meta["bytes_from"] == "events_bot"


def test_shared_detail_reraises_without_archive():
    from types import SimpleNamespace
    import pytest
    from raas_compliance.adapters.base import Candidate
    from raas_compliance.reuse import SHARED, SharedAdapter, fetch_shared_detail
    from raas_compliance.vendor.events_bot.fetch import FetchError

    class Http:
        def get(self, url, **kw):
            raise FetchError(url, "http", "418")

    ctx = SimpleNamespace(http=Http(), db=SimpleNamespace(one=lambda sql, args: None))
    c = Candidate(url="https://www.rbi.org.in/x", title="t", issue_date=None, ref_raw=None,
                  doc_type="rbi_notification", meta={})
    with pytest.raises(FetchError):
        fetch_shared_detail(ctx, SharedAdapter(SHARED["rbi_pr"]), c)


def test_circular_does_not_take_cited_fema_number_as_alias():
    from raas_compliance.adapters.base import Candidate, Detail
    from raas_compliance.adapters.rbi import RbiNotificationsBackfill
    a = RbiNotificationsBackfill()
    c = Candidate(url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13445", title="Authorised Persons")
    d = Detail(text="RBI/2026-27/78\nA.P. (DIR Series) Circular No. 09\nMay 06, 2026\nThe regulations have been "
                    "notified vide Notification No. FEMA 401/2026-RB dated May 06, 2026.", pages=1)
    n, _, aliases = a.ref_for(c, d)
    assert not n.startswith("FEMA") and "FEMA 401/2026-RB" not in aliases


def test_time_budget_stops_new_detail_fetches():
    import time
    from raas_compliance.ingest import Ctx, SourceResult
    ctx = Ctx(http=None, db=None, deadline=time.monotonic() - 1)
    assert ctx.out_of_time()
    assert not Ctx(http=None, db=None).out_of_time()
    r = SourceResult("x", out_of_time=True)
    assert "time budget" in r.line()
