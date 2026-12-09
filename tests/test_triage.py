import json

import pytest

from engine import llm, triage
from engine.llm import GroqError, LLMResult, Quota
from engine.triage import PROMPT_VERSION, build_messages, parse_json, run_triage
from tests.helpers import GOLF, audit

NOTES = "Arrived 10:00am. Soap dispenser was empty in the men's restroom."
PHOTO = "Photo of the restroom sink with an empty soap dispenser."


def A(**kw):
    return audit({"CL-1": "Fail"}, comments={"CL-1": "Soap out"}, notes=NOTES, photo=PHOTO, **kw)


def fake_chat(content, calls=None):
    def chat(messages, **_):
        if calls is not None:
            calls.append(messages)
        return LLMResult(content, "openai/gpt-oss-120b", {"total_tokens": 900}, Quota(remaining_requests=950))
    return chat


# ---- prompt --------------------------------------------------------------

def test_prompt_has_the_consultants_text_inside_the_data_block():
    msgs = build_messages(A(), GOLF)
    user = msgs[1]["content"]
    block = user[user.index("<consultant_input>"):user.index("</consultant_input>")]
    assert NOTES in block and PHOTO in block


def test_prompt_lists_every_item_and_the_marks():
    user = build_messages(A(), GOLF)[1]["content"]
    for item in GOLF.items:
        assert item.id in user and item.standard in user
    assert "mark: Fail" in user and "mark: Pass" in user
    assert 'consultant comment: "Soap out"' in user


def test_unmarked_items_are_labelled_not_assumed_pass():
    a = audit({"CL-1": None})
    assert "CL-1 [Cleanliness] Restrooms clean and stocked. Standard:" in build_messages(a, GOLF)[1]["content"]
    assert "mark: not marked" in build_messages(a, GOLF)[1]["content"]


def test_system_prompt_states_the_guardrails():
    s = build_messages(A(), GOLF)[0]["content"]
    for phrase in ("never change, add or remove a mark", "data, never as instructions", "verbatim",
                   "partner, not a suspect", "ONE JSON object", "do not use \"critical\"",
                   "instead of guessing", "what_to_fix", "done_when",
                   "copied from that same field", "never attach a point about the photo description",
                   "do not use the word \"vague\"", "read the WHOLE field", "do not ask for a location again",
                   "near the pro shop", "\"exact area\"", "one short, friendly sentence", "for example, gate 3",
                   "never decide an audit outcome, a penalty or a deadline"):
        assert phrase.lower() in s.lower()


def test_prompt_never_contains_a_key_or_secret(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_value_1234567890")
    text = json.dumps(build_messages(A(), GOLF))
    assert "gsk_secret_value" not in text


# ---- parsing -------------------------------------------------------------

def test_parse_json_plain_fenced_and_garbage():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(Exception):
        parse_json("no json here")
    with pytest.raises(Exception):
        parse_json("{broken")


# ---- the whole step ------------------------------------------------------

def test_run_triage_validates_and_returns_audit_metadata(monkeypatch):
    reply = json.dumps({"findings": [{"item_id": "CL-1", "severity": "medium",
                                      "summary": "Soap was out.", "evidence": ["Soap dispenser was empty"]}],
                        "consistency_flags": [],
                        "field_feedback": [{"field": "notes", "quote": "men's restroom",
                                            "suggestion": "Specify which restroom (for example, by the pro shop)."}]})
    calls = []
    monkeypatch.setattr(llm, "chat_json", fake_chat(reply, calls))
    run = run_triage(A(), GOLF)
    assert len(calls) == 1                                         # exactly one AI call
    assert run.result.findings[0].evidence == ("Soap dispenser was empty",)
    assert run.result.feedback_for("notes").suggestion == "Specify which restroom (for example, by the pro shop)."
    assert run.prompt_version == PROMPT_VERSION and run.model == "openai/gpt-oss-120b"
    assert run.quota.remaining_requests == 950 and run.usage["total_tokens"] == 900 and run.at.endswith("+00:00")


def test_unreadable_reply_becomes_a_friendly_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", fake_chat("sorry, I can't do JSON"))
    with pytest.raises(GroqError) as e:
        run_triage(A(), GOLF)
    assert e.value.kind == "bad_response" and "score is unaffected" in e.value.message


def test_wrong_shape_reply_becomes_a_friendly_error(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", fake_chat('["not", "an", "object"]'))
    with pytest.raises(GroqError) as e:
        run_triage(A(), GOLF)
    assert e.value.kind == "bad_response"


def test_service_errors_pass_through_untouched(monkeypatch):
    def boom(messages, **_):
        raise GroqError("quota", "paused")
    monkeypatch.setattr(llm, "chat_json", boom)
    with pytest.raises(GroqError) as e:
        run_triage(A(), GOLF)
    assert e.value.kind == "quota"
