"""notes.build keeps going past a model failure and leaves the failed record pending (11 Dec 2026 run)."""
import json

import httpx
import pytest

from raas_compliance import notes
from raas_compliance.vendor.events_bot.llm_client import LLM, LLMConfig, LLMUnavailable


class FakeDb:
    def __init__(self):
        self.deleted = []

    def q(self, sql, args=None):
        if sql.startswith("delete from notes"):
            self.deleted.append(args[0])
        return []


def _recs(*refs):
    return [{"ref_norm": r} for r in refs]


def test_failure_on_one_record_is_skipped_and_left_pending(monkeypatch):
    monkeypatch.setattr(notes, "pending_records", lambda db, limit: _recs("A", "B", "C"))

    def fake(db, llm, rec, ents):
        if rec["ref_norm"] == "B":
            raise LLMUnavailable("reply is not JSON")
        return {"parts": 4, "dropped_sentences": 0}

    monkeypatch.setattr(notes, "build_for_record", fake)
    db = FakeDb()
    out = notes.build(db, object(), 30)
    assert out["records"] == 2 and out["parts"] == 8
    assert out["model_failures"] == 1 and out["deferred"] == 0
    assert db.deleted == ["B"]


def test_three_failures_in_a_row_stop_the_run(monkeypatch):
    monkeypatch.setattr(notes, "pending_records", lambda db, limit: _recs(*"ABCDE"))

    def boom(db, llm, rec, ents):
        raise LLMUnavailable("down")

    monkeypatch.setattr(notes, "build_for_record", boom)
    db = FakeDb()
    out = notes.build(db, object(), 30)
    assert out["model_failures"] == 3 and out["deferred"] == 2
    assert db.deleted == ["A", "B", "C"]


def test_empty_model_reply_raises_llm_unavailable_with_reason():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": ""}, "finish_reason": "length"}]})

    llm = LLM(LLMConfig(base_url="http://model.invalid", model="m"))
    llm.http = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(LLMUnavailable, match="finish_reason=length"):
        llm.ask("t", "s", "u", {"type": "object"}, max_tokens=8)


def test_valid_model_reply_is_returned():
    body = {"means": "x", "action": "No action"}

    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}, "finish_reason": "stop"}]})

    llm = LLM(LLMConfig(base_url="http://model.invalid", model="m"))
    llm.http = httpx.Client(transport=httpx.MockTransport(handler))
    assert llm.ask("t", "s", "u", {"type": "object"}) == body
