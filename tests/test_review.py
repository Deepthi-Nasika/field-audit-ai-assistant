"""The Review input click: free checks, one AI call per changed input, two feedback rounds."""
import dataclasses

from engine.guardrails import validate_triage
from engine.llm import GroqError
from engine.review import (FEEDBACK, GAPS, MAX_FEEDBACK_ROUNDS, PASSED, Outcome, ReviewState, retry,
                           review, visible_feedback)
from engine.triage import TriageRun
from tests.helpers import GOLF, audit

NOTES = "Floor looked a little dirty near the pro shop."
PHOTO = "Photo of the pro shop floor."
VAGUE_REPLY = {"field_feedback": [{"field": "notes", "quote": "a little dirty",
                                   "suggestion": "Say what was on the floor (for example, mud) and how large the area was."}]}
CLEAR_REPLY = {"field_feedback": []}


def A(**kw):
    kw.setdefault("notes", NOTES)
    kw.setdefault("photo", PHOTO)
    return audit(**kw)


class FakeAI:
    """Returns the replies in order (the last one repeats) and counts calls."""

    def __init__(self, *replies, error=None):
        self.replies, self.error, self.calls = replies, error, 0

    def __call__(self, a, standards):
        self.calls += 1
        if self.error:
            return Outcome(error=self.error)
        raw = self.replies[min(self.calls, len(self.replies)) - 1]
        return Outcome(run=TriageRun(validate_triage(raw, a, standards), "m", "triage-v2", {}, None, "t"))


def test_missing_input_stops_before_any_ai_call():
    ai, state = FakeAI(CLEAR_REPLY), ReviewState()
    status, gaps = review(state, A(marks={"CL-1": None}, notes=""), GOLF, ai)
    assert status == GAPS and ai.calls == 0 and state.clicked
    assert [g.field for g in gaps] == ["item", "notes"]


def test_empty_form_stops_before_any_ai_call():
    ai = FakeAI(CLEAR_REPLY)
    assert review(ReviewState(), audit(default=None), GOLF, ai)[0] == GAPS and ai.calls == 0


def test_clear_input_passes_in_one_call():
    ai, state = FakeAI(CLEAR_REPLY), ReviewState()
    a = A()
    assert review(state, a, GOLF, ai) == (PASSED, [])
    assert ai.calls == 1 and state.status(a.fingerprint()) == PASSED


def test_vague_input_cannot_be_kept_unchanged():
    ai, state, a = FakeAI(VAGUE_REPLY), ReviewState(), A()
    assert review(state, a, GOLF, ai)[0] == FEEDBACK
    assert state.status(a.fingerprint()) == FEEDBACK and state.rounds == 1
    for _ in range(3):                                  # clicking again never keeps it
        assert review(state, a, GOLF, ai)[0] == FEEDBACK and state.blocked
    assert ai.calls == 1 and state.rounds == 1          # and no extra AI calls are spent


def test_a_flag_on_a_pass_mark_alone_can_be_kept():
    reply = {"field_feedback": [], "consistency_flags": [{"item_id": "CL-2", "quote": "a little dirty", "note": "Check."}]}
    ai, state, a = FakeAI(reply), ReviewState(), A()
    assert review(state, a, GOLF, ai)[0] == FEEDBACK
    assert review(state, a, GOLF, ai)[0] == PASSED and not state.blocked


def test_editing_only_some_flagged_fields_still_blocks():
    reply = {"field_feedback": [
        {"field": "notes", "quote": "a little dirty", "suggestion": "Say roughly how large the area was."},
        {"field": "photo", "quote": "pro shop floor", "suggestion": "Describe what is on the floor in the photo."}]}
    ai, state = FakeAI(reply), ReviewState()
    review(state, A(), GOLF, ai)
    half = A(notes="Mud across 2 m by the pro shop door at 10:15am.")
    assert review(state, half, GOLF, ai)[0] == FEEDBACK and state.blocked and ai.calls == 1


def test_edited_input_is_reviewed_again():
    ai, state = FakeAI(VAGUE_REPLY, CLEAR_REPLY), ReviewState()
    review(state, A(), GOLF, ai)
    better = A(notes="Mud and grass clippings across about 2 square metres by the pro shop door at 10:15am.")
    assert review(state, better, GOLF, ai)[0] == PASSED and ai.calls == 2


def test_editing_a_field_hides_only_that_fields_note():
    a = A(marks={"CL-1": "Fail"}, comments={"CL-1": "Soap out"})
    reply = {"field_feedback": [
        {"field": "notes", "quote": "a little dirty", "suggestion": "Say roughly how large the area was."},
        {"field": "photo", "quote": "pro shop floor", "suggestion": "Describe what is on the floor in the photo."},
        {"field": "item", "item_id": "CL-1", "quote": "Soap out", "suggestion": "Specify which restroom (for example, men's by the pro shop)."}],
        "consistency_flags": [{"item_id": "CL-2", "quote": "dirty near the pro shop", "note": "Check the mark."}]}
    ai, state = FakeAI(reply), ReviewState()
    review(state, a, GOLF, ai)
    full = state.outcome.result(a, GOLF)
    assert len(visible_feedback(state, full, a).feedback) == 3

    edited = A(marks={"CL-1": "Fail"}, comments={"CL-1": "Soap out"}, notes="Mud across 2 m by the pro shop door.")
    shown = visible_feedback(state, full, edited)
    assert [f.field for f in shown.feedback] == ["photo", "item"]
    assert shown.flags == []                      # its quote is no longer in the text

    recommented = A(marks={"CL-1": "Fail"}, comments={"CL-1": "Men's room soap out at 10am"})
    assert [f.field for f in visible_feedback(state, full, recommented).feedback] == ["notes", "photo"]
    remarked = A(marks={"CL-1": "Fail", "CL-2": "Fail"}, comments={"CL-1": "Soap out"})
    assert visible_feedback(state, full, remarked).flags == []     # the flagged item's mark changed


def test_feedback_rounds_stop_at_the_limit():
    ai, state = FakeAI(VAGUE_REPLY), ReviewState()
    for n in range(MAX_FEEDBACK_ROUNDS):
        assert review(state, A(notes=f"{NOTES} Edit {n}."), GOLF, ai)[0] == FEEDBACK
    assert review(state, A(notes=f"{NOTES} Final edit."), GOLF, ai)[0] == PASSED
    assert state.rounds == MAX_FEEDBACK_ROUNDS and ai.calls == MAX_FEEDBACK_ROUNDS + 1


def test_editing_after_passing_needs_a_new_review():
    ai, state, a = FakeAI(CLEAR_REPLY), ReviewState(), A()
    review(state, a, GOLF, ai)
    changed = A(marks={"CL-1": "N/A"})
    assert state.status(changed.fingerprint()) is None


def test_a_fail_with_no_detail_gets_system_feedback_even_without_ai():
    ai, state = FakeAI(error=GroqError("no_key", "no Groq key")), ReviewState()
    a = A(marks={"CL-1": "Fail"})
    assert review(state, a, GOLF, ai)[0] == FEEDBACK
    result = state.outcome.result(a, GOLF)
    assert result.feedback_for("item", "CL-1").origin == "system"
    assert review(state, a, GOLF, ai)[0] == FEEDBACK and state.blocked   # must write what was seen
    written = A(marks={"CL-1": "Fail"}, comments={"CL-1": "Men's room soap out at 10am"})
    assert review(state, written, GOLF, ai)[0] == PASSED


def test_without_ai_clean_input_passes_on_the_rules_alone():
    ai, state = FakeAI(error=GroqError("network", "down")), ReviewState()
    assert review(state, A(), GOLF, ai)[0] == PASSED and state.outcome.error.kind == "network"


def test_retry_calls_the_ai_again_for_the_same_input():
    ai, state, a = FakeAI(CLEAR_REPLY), ReviewState(), A()
    review(state, a, GOLF, ai)
    retry(state)
    assert state.status(a.fingerprint()) is None
    review(state, a, GOLF, ai)
    assert ai.calls == 2


def test_state_is_a_plain_dataclass_for_session_storage():
    assert dataclasses.is_dataclass(ReviewState()) and ReviewState().status("x") is None


# ---- later rounds only ask about what was edited ------------------------------------

TWO_FIELDS = {"field_feedback": [
    {"field": "notes", "quote": "a little dirty", "suggestion": "Say roughly how large the area was."}]}
NEW_PHOTO_POINT = {"field_feedback": [
    {"field": "photo", "quote": "pro shop floor", "suggestion": "Describe what is on the floor in the photo."}]}


def test_a_field_that_passed_isnt_questioned_later_when_unchanged():
    """Round 1 asks about the notes only. After the notes are edited, the AI suddenly asks
    about the unchanged photo: that question is dropped and the review passes."""
    ai, state = FakeAI(TWO_FIELDS, NEW_PHOTO_POINT), ReviewState()
    assert review(state, A(), GOLF, ai)[0] == FEEDBACK
    edited = A(notes="Mud across about 2 m by the pro shop door at 10:15am.")
    assert review(state, edited, GOLF, ai)[0] == PASSED and ai.calls == 2


def test_an_edited_field_can_still_get_a_follow_up_question():
    still_vague = {"field_feedback": [
        {"field": "notes", "quote": "a bit muddy", "suggestion": "Say roughly how large the area was."}]}
    ai, state = FakeAI(TWO_FIELDS, still_vague), ReviewState()
    review(state, A(), GOLF, ai)
    edited = A(notes="Floor by the pro shop was a bit muddy.")
    assert review(state, edited, GOLF, ai)[0] == FEEDBACK and state.rounds == 2


def test_the_first_review_checks_every_field():
    ai, state = FakeAI(NEW_PHOTO_POINT), ReviewState()
    assert review(state, A(), GOLF, ai)[0] == FEEDBACK
    assert [f.field for f in state.outcome.result(A(), GOLF).feedback] == ["photo"]


def test_a_kept_flag_isnt_raised_again_after_an_unrelated_edit():
    flag = {"field_feedback": [], "consistency_flags": [{"item_id": "CL-2", "quote": "a little dirty", "note": "Check."}]}
    ai, state = FakeAI(flag, flag), ReviewState()
    review(state, A(), GOLF, ai)
    assert review(state, A(), GOLF, ai)[0] == PASSED            # kept
    other = A(photo="Photo of the pro shop floor near the door, taken at 10:15am.")
    assert review(state, other, GOLF, ai)[0] == PASSED and ai.calls == 2
