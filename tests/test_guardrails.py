import pytest

from engine.guardrails import (MAX_FEEDBACK, SYSTEM_SUGGESTION, TriageParseError, quote_in_text,
                               validate_triage)
from tests.helpers import GOLF, audit

NOTES = "Arrived 10:00am. Soap dispenser was empty in the men's restroom.\nCart barn tag dated 03/2024."
PHOTO = "Photo of the extinguisher tag showing 03/2024."


def A(marks=None, comments=None, notes=NOTES, photo=PHOTO):
    return audit(marks or {}, comments=comments, notes=notes, photo=photo)


def run(raw, a=None):
    return validate_triage(raw, a or A({"CL-1": "Fail"}), GOLF)


# ---- quote matching ------------------------------------------------------

@pytest.mark.parametrize("quote", [
    "Soap dispenser was empty", "soap DISPENSER was empty", "  soap   dispenser\nwas empty ",
    '"Soap dispenser was empty."', "tag dated 03/2024",
])
def test_real_quotes_match(quote):
    assert quote_in_text(quote, NOTES)


@pytest.mark.parametrize("quote", ["The soap dispenser was broken", "toilet overflowing", "", "ab", None])
def test_made_up_or_empty_quotes_do_not_match(quote):
    assert not quote_in_text(quote, NOTES)


# ---- findings ------------------------------------------------------------

def test_valid_quote_is_kept_and_summary_used():
    r = run({"findings": [{"item_id": "CL-1", "severity": "medium",
                           "summary": "Soap was out in the restroom.", "evidence": ["Soap dispenser was empty"]}]})
    f = r.findings[0]
    assert (f.item_id, f.severity, f.severity_source) == ("CL-1", "medium", "ai")
    assert f.evidence == ("Soap dispenser was empty",) and not f.needs_detail
    assert f.summary == "Soap was out in the restroom." and not r.feedback


def test_fabricated_quote_is_dropped_and_counted():
    r = run({"findings": [{"item_id": "CL-1", "severity": "high", "summary": "x",
                           "evidence": ["The restroom floor was flooded", "Soap dispenser was empty"]}]})
    assert r.findings[0].evidence == ("Soap dispenser was empty",)
    assert r.dropped_quotes == 1


def test_no_valid_quote_and_no_comment_means_needs_detail_and_system_feedback_on_the_item():
    r = run({"findings": [{"item_id": "CL-1", "severity": "low", "summary": "x", "evidence": ["made up"]}]},
            A({"CL-1": "Fail"}, notes="Nothing specific here at all, just a general visit.", photo="Photo of the lobby entrance."))
    f = r.findings[0]
    assert f.needs_detail and f.evidence == ()
    fb = r.feedback_for("item", "CL-1")
    assert fb.origin == "system" and fb.suggestion == SYSTEM_SUGGESTION and "for example" in fb.suggestion


def test_the_consultants_own_comment_counts_as_evidence():
    a = A({"CL-1": "Fail"}, comments={"CL-1": "Paper towels out at 10:15am"}, notes="General visit notes about parking.", photo="Photo of the lobby.")
    f = run({"findings": []}, a).findings[0]
    assert f.evidence == ("Paper towels out at 10:15am",) and not f.needs_detail


def test_every_fail_item_appears_even_if_the_ai_skips_it():
    a = A({"CL-1": "Fail", "SG-1": "Fail"})
    r = run({"findings": []}, a)
    assert [f.item_id for f in r.findings] == ["CL-1", "SG-1"]
    assert all(f.severity is None and f.severity_source == "none" for f in r.findings)


def test_ai_cannot_create_a_finding_for_a_pass_na_or_unknown_item():
    a = A({"CL-1": "Fail", "CL-2": "N/A"})
    r = run({"findings": [
        {"item_id": "CL-3", "severity": "high", "summary": "bad", "evidence": ["Soap dispenser was empty"]},
        {"item_id": "CL-2", "severity": "high", "summary": "bad", "evidence": []},
        {"item_id": "ZZ-9", "severity": "high", "summary": "bad", "evidence": []}]}, a)
    assert [f.item_id for f in r.findings] == ["CL-1"]


def test_critical_items_get_critical_from_the_rule_not_the_ai():
    a = A({"SF-1": "Fail"})
    f = run({"findings": [{"item_id": "SF-1", "severity": "low", "summary": "x", "evidence": []}]}, a).findings[0]
    assert (f.severity, f.severity_source) == ("critical", "rule")


@pytest.mark.parametrize("sev", ["critical", "URGENT", "", None, 3])
def test_unusable_severity_is_left_unrated(sev):
    f = run({"findings": [{"item_id": "CL-1", "severity": sev, "summary": "x", "evidence": []}]}).findings[0]
    assert f.severity is None and f.severity_source == "none"


def test_severity_is_case_insensitive():
    f = run({"findings": [{"item_id": "CL-1", "severity": " High ", "summary": "x", "evidence": []}]}).findings[0]
    assert f.severity == "high"


def test_empty_summary_gets_a_neutral_default_and_long_ones_are_clipped():
    f = run({"findings": [{"item_id": "CL-1", "severity": "low", "summary": "  ", "evidence": []}]}).findings[0]
    assert f.summary == "Marked Fail: Restrooms clean and stocked."
    f2 = run({"findings": [{"item_id": "CL-1", "summary": "w " * 500, "evidence": []}]}).findings[0]
    assert len(f2.summary) <= 300


def test_quotes_capped_at_three_and_deduplicated():
    q = ["Soap dispenser was empty", "soap dispenser was empty", "Arrived 10:00am", "Cart barn tag", "tag dated 03/2024"]
    f = run({"findings": [{"item_id": "CL-1", "evidence": q}]}).findings[0]
    assert len(f.evidence) == 3 and len(set(e.lower() for e in f.evidence)) == 3


# ---- consistency flags ---------------------------------------------------

def test_flag_on_a_pass_item_with_a_real_quote_is_kept():
    a = A({"CL-1": "Pass"})
    r = run({"consistency_flags": [{"item_id": "CL-1", "quote": "Soap dispenser was empty",
                                    "note": "Worth double-checking against the Pass mark."}]}, a)
    assert (r.flags[0].item_id, r.flags[0].mark) == ("CL-1", "Pass")
    assert "double-checking" in r.flags[0].note and not r.findings


def test_flag_with_a_fabricated_quote_is_dropped():
    r = run({"consistency_flags": [{"item_id": "CL-1", "quote": "floor was filthy", "note": "n"}]}, A({"CL-1": "Pass"}))
    assert not r.flags and r.dropped_quotes == 1


def test_flag_on_a_fail_or_unknown_item_is_dropped_and_duplicates_collapse():
    a = A({"CL-1": "Fail", "CL-2": "Pass"})
    good = {"item_id": "CL-2", "quote": "Soap dispenser was empty", "note": "n"}
    r = run({"consistency_flags": [{**good, "item_id": "CL-1"}, {**good, "item_id": "NOPE"}, good, good]}, a)
    assert [f.item_id for f in r.flags] == ["CL-2"]


def test_flags_are_capped():
    a = A()   # every item defaults to Pass
    flags = [{"item_id": i.id, "quote": "Soap dispenser was empty", "note": "n"} for i in GOLF.items]
    assert len(run({"consistency_flags": flags}, a).flags) == 5


# ---- field feedback ------------------------------------------------------

SPOT = "Say what was on the floor (for example, mud or a spill) and how large the area was."


def fb(field, quote, suggestion=SPOT, item_id=None):
    out = {"field": field, "quote": quote, "suggestion": suggestion}
    if item_id:
        out["item_id"] = item_id
    return out


VAGUE = A({"CL-1": "Fail"}, comments={"CL-1": "Floor looked a little dirty"},
          notes="Arrived 10:00am. Things seemed kind of messy.", photo="Photo of the floor.")


def test_feedback_for_notes_photo_and_a_fail_item_is_kept_in_field_order():
    r = run({"field_feedback": [fb("item", "a little dirty", item_id="CL-1"), fb("photo", "Photo of the floor"),
                                fb("notes", "kind of messy")]}, VAGUE)
    assert [(f.field, f.item_id) for f in r.feedback] == [("notes", None), ("photo", None), ("item", "CL-1")]
    assert r.feedback_for("notes").quote == "kind of messy"
    assert r.feedback_for("item", "CL-1").suggestion == SPOT


def test_a_photo_point_attached_to_an_item_moves_back_to_the_photo_field():
    # the bug seen in testing: a note about the photo description shown under a Safety item
    r = run({"field_feedback": [fb("item", "Photo of the floor", item_id="CL-1")]}, VAGUE)
    assert [(f.field, f.item_id) for f in r.feedback if f.origin == "ai"] == [("photo", None)]


def test_a_duplicate_of_the_same_point_is_shown_once():
    r = run({"field_feedback": [fb("photo", "Photo of the floor"),
                                fb("item", "Photo of the floor", item_id="SF-1")]}, VAGUE)
    assert [(f.field, f.item_id) for f in r.feedback if f.origin == "ai"] == [("photo", None)]


def test_feedback_whose_quote_is_nowhere_in_the_input_is_dropped():
    r = run({"field_feedback": [fb("notes", "the carpet was torn"), fb("photo", "")]}, VAGUE)
    assert [f for f in r.feedback if f.origin == "ai"] == [] and r.dropped_quotes == 1


def test_feedback_on_a_pass_item_or_unknown_field_is_dropped():
    a = A({"CL-1": "Fail", "CL-2": "Pass"}, comments={"CL-1": "Soap out", "CL-2": "Floor a bit sticky"},
          notes="Notes.", photo="Photo.")
    r = run({"field_feedback": [fb("item", "a bit sticky", item_id="CL-2"), fb("signage", "Soap out")]}, a)
    assert [(f.field, f.item_id) for f in r.feedback] == [("item", "CL-1")]   # moved to where "Soap out" lives


def test_suggestion_is_one_clean_sentence_and_required():
    r = run({"field_feedback": [fb("notes", "kind of messy", "  specify   the spot (for example, gate 3)  ")]}, VAGUE)
    assert r.feedback_for("notes").suggestion == "Specify the spot (for example, gate 3)."
    for bad in ("", "Add it", None, 5, ["a list"]):
        assert run({"field_feedback": [fb("notes", "kind of messy", bad)]}, VAGUE).feedback_for("notes") is None
    long = run({"field_feedback": [fb("notes", "kind of messy", "Specify " + "the area " * 60)]}, VAGUE)
    assert len(long.feedback_for("notes").suggestion) <= 201


def test_one_entry_per_field():
    r = run({"field_feedback": [fb("notes", "kind of messy"), fb("notes", "Arrived 10:00am", "Add the time you saw it.")]}, VAGUE)
    assert [f.quote for f in r.feedback if f.field == "notes"] == ["kind of messy"]


def test_ai_feedback_is_capped_but_system_feedback_is_always_added():
    fails = {i: "Fail" for i in ("CL-1", "CL-2", "CL-3", "CL-4", "SG-1", "SG-2", "SG-3")}
    comments = {i: f"issue at spot {n} today" for n, i in enumerate(("CL-1", "CL-2", "CL-3", "CL-4", "SG-1"))}
    a = A(fails, comments=comments, notes="General notes about parking.", photo="Photo of the lobby.")
    raw = {"field_feedback": [fb("notes", "General notes"), fb("photo", "Photo of the lobby")]
           + [fb("item", comments[i], item_id=i) for i in comments]}
    r = run(raw, a)
    assert len([f for f in r.feedback if f.origin == "ai"]) == MAX_FEEDBACK
    assert {f.item_id for f in r.feedback if f.origin == "system"} == {"SG-2", "SG-3"}


def test_ai_feedback_on_an_item_replaces_the_system_note_for_it():
    r = run({"field_feedback": [fb("item", "a little dirty", item_id="CL-1")]}, VAGUE)
    assert [(f.item_id, f.origin) for f in r.feedback if f.field == "item"] == [("CL-1", "ai")]


def test_clear_input_gets_no_feedback():
    r = run({"field_feedback": []}, A({"CL-1": "Fail"}, comments={"CL-1": "Soap out at 10:15am"}))
    assert r.feedback == [] and not r.needs_attention


def test_a_flag_alone_also_needs_attention():
    r = run({"consistency_flags": [{"item_id": "CL-2", "quote": "Soap dispenser was empty", "note": "Check the mark."}]},
            A({"CL-1": "Fail", "CL-2": "Pass"}, comments={"CL-1": "Soap out"}))
    assert r.needs_attention and r.flag_for("CL-2")


# ---- corrective actions and deadlines --------------------------------------

ACTION = {"what_to_fix": "Restock the soap in the men's restroom.",
          "steps": ["Refill the soap dispenser.", "Add soap to the hourly restroom check.", "Refill the soap dispenser."],
          "done_when": "Every restroom dispenser has soap at the next check."}


def test_complete_ai_action_is_kept_and_steps_deduplicated():
    f = run({"findings": [{"item_id": "CL-1", "severity": "medium", "evidence": ["Soap dispenser was empty"], **ACTION}]}).findings[0]
    assert f.action_source == "ai" and f.what_to_fix == ACTION["what_to_fix"]
    assert f.steps == ("Refill the soap dispenser.", "Add soap to the hourly restroom check.")


@pytest.mark.parametrize("broken", [
    {"steps": ["Only one step."]}, {"steps": "not a list"}, {"what_to_fix": ""}, {"done_when": None},
])
def test_incomplete_ai_action_falls_back_to_the_standard(broken):
    f = run({"findings": [{"item_id": "CL-1", "evidence": ["Soap dispenser was empty"], **ACTION, **broken}]}).findings[0]
    assert f.action_source == "standard"
    assert f.done_when == GOLF.item("CL-1").standard and 2 <= len(f.steps) <= 4


def test_steps_are_capped_at_four():
    steps = [f"Step number {n} to take." for n in range(8)]
    f = run({"findings": [{"item_id": "CL-1", "evidence": ["Soap dispenser was empty"], **ACTION, "steps": steps}]}).findings[0]
    assert len(f.steps) == 4


def test_no_evidence_means_no_ai_specifics_in_the_action():
    a = A({"CL-1": "Fail"}, notes="General notes about the parking area today.", photo="Photo of the lobby.")
    f = run({"findings": [{"item_id": "CL-1", **ACTION}]}, a).findings[0]
    assert f.needs_detail and f.action_source == "standard" and "men's restroom" not in f.what_to_fix


@pytest.mark.parametrize("field,value", [
    ("what_to_fix", "Fix this violation of the standard now."),
    ("done_when", "No more negligent restocking."),
    ("steps", ["Stop the careless cleaning.", "Retrain staff."]),
])
def test_harsh_wording_in_an_action_is_replaced_with_the_standard(field, value):
    r = run({"findings": [{"item_id": "CL-1", "evidence": ["Soap dispenser was empty"], **ACTION, field: value}]})
    f = r.findings[0]
    assert f.action_source == "standard" and r.tone_replaced == 1


def test_harsh_summary_and_flag_note_are_replaced():
    a = A({"CL-1": "Fail", "CL-2": "Pass"}, comments={"CL-1": "Soap out"})
    r = run({"findings": [{"item_id": "CL-1", "summary": "An unacceptable restroom failure."}],
             "consistency_flags": [{"item_id": "CL-2", "quote": "Soap dispenser was empty", "note": "Clear breach."}]}, a)
    assert r.findings[0].summary == "Marked Fail: Restrooms clean and stocked."
    assert "breach" not in r.flags[0].note and r.tone_replaced == 2


def test_harsh_feedback_is_dropped():
    r = run({"field_feedback": [fb("notes", "kind of messy", "Rewrite these sloppy notes properly.")]}, VAGUE)
    assert r.feedback_for("notes") is None and r.tone_replaced == 1


def test_word_inside_a_longer_word_is_not_harsh():
    f = run({"findings": [{"item_id": "CL-1", "evidence": ["Soap dispenser was empty"], **ACTION,
                           "what_to_fix": "Restock the default soap supply."}]}).findings[0]
    assert f.action_source == "ai"   # "default" contains "fault" but isn't harsh


@pytest.mark.parametrize("sev,hours", [("low", 72), ("medium", 48), ("high", 24)])
def test_deadline_comes_from_the_standard_by_severity(sev, hours):
    f = run({"findings": [{"item_id": "CL-1", "severity": sev, "evidence": []}]}).findings[0]
    assert f.deadline_hours == hours


def test_critical_items_get_the_shortest_deadline_and_unrated_gets_none():
    a = A({"SF-1": "Fail", "CL-1": "Fail"})
    r = run({"findings": [{"item_id": "CL-1", "severity": "urgent"}]}, a)
    by = {f.item_id: f for f in r.findings}
    assert by["SF-1"].deadline_hours == GOLF.deadline_hours["high"] and by["CL-1"].deadline_hours is None


# ---- malformed replies ---------------------------------------------------

@pytest.mark.parametrize("raw", [[], "text", None, 5])
def test_non_object_reply_is_rejected(raw):
    with pytest.raises(TriageParseError):
        run(raw)


@pytest.mark.parametrize("key", ["findings", "consistency_flags", "field_feedback"])
def test_malformed_section_is_rejected(key):
    with pytest.raises(TriageParseError):
        run({key: "not a list"})


def test_empty_object_is_fine_and_still_lists_fail_items():
    r = run({})
    assert [f.item_id for f in r.findings] == ["CL-1"] and not r.flags


def test_garbage_entries_inside_lists_are_skipped_not_fatal():
    r = run({"findings": [None, 5, "x", {"item_id": 7}], "consistency_flags": [None, "x"], "field_feedback": [None, 3]})
    assert [f.item_id for f in r.findings] == ["CL-1"] and not r.flags


# ---- the hedge rule: a short Fail comment that hedges is always asked about -------------

def test_hedged_short_fail_comment_gets_a_system_note_even_when_the_ai_misses_it():
    a = A({"CL-2": "Fail"}, comments={"CL-2": "Floor looked a little dirty"}, notes="Notes.", photo="Photo.")
    r = run({"field_feedback": []}, a)
    fb = r.feedback_for("item", "CL-2")
    assert fb and fb.origin == "system" and fb.quote == "Floor looked a little dirty"
    assert fb.suggestion.startswith("Say where it was")


def test_hedge_rule_does_not_repeat_a_point_the_ai_already_made():
    a = A({"CL-2": "Fail"}, comments={"CL-2": "Floor looked a little dirty"}, notes="Notes.", photo="Photo.")
    r = run({"field_feedback": [fb("item", "a little dirty", item_id="CL-2")]}, a)
    assert [f.origin for f in r.feedback if f.item_id == "CL-2"] == ["ai"]


def test_specific_or_longer_comments_are_not_caught_by_the_hedge_rule():
    for comment in ("Mud trail about 2 m long by the pro shop door at 10am",
                    "Clubhouse lobby floor a little dirty: mud by the entrance mat, about 1 m wide",
                    "Soap out in men's room"):
        a = A({"CL-2": "Fail"}, comments={"CL-2": comment}, notes="Notes.", photo="Photo.")
        assert run({"field_feedback": []}, a).feedback_for("item", "CL-2") is None, comment


def test_hedge_rule_only_looks_at_fail_comments():
    a = A({"CL-2": "Pass"}, comments={"CL-2": "Floor a little dirty"}, notes="Notes.", photo="Photo.")
    assert run({"field_feedback": []}, a).feedback == []


# ---- consultant severity -------------------------------------------------------------

def test_consultant_can_change_a_severity_and_the_deadline_follows_the_standard():
    from engine.guardrails import with_consultant_severity
    a = A({"CL-1": "Fail"}, comments={"CL-1": "Soap out in men's room"}, notes="Notes.", photo="Photo.")
    r = run({"findings": [{"item_id": "CL-1", "severity": "medium"}]}, a)
    changed = with_consultant_severity(r, {"CL-1": "high"}, GOLF).findings[0]
    assert (changed.severity, changed.severity_source, changed.suggested_severity) == ("high", "consultant", "medium")
    assert changed.deadline_hours == GOLF.deadline_hours["high"]
    same = with_consultant_severity(r, {"CL-1": "medium"}, GOLF).findings[0]
    assert same.severity_source == "ai"                   # confirming the suggestion changes nothing


def test_consultant_cannot_change_a_critical_items_severity():
    from engine.guardrails import with_consultant_severity
    crit = next(i for i in GOLF.items if i.critical)
    a = A({crit.id: "Fail"}, comments={crit.id: "Tag expired March 2026 at the pro shop"}, notes="N.", photo="P.")
    f = with_consultant_severity(run({"findings": []}, a), {crit.id: "low"}, GOLF).findings[0]
    assert (f.severity, f.severity_source) == ("critical", "rule")


def test_unknown_severity_choice_is_ignored():
    from engine.guardrails import with_consultant_severity
    a = A({"CL-1": "Fail"}, comments={"CL-1": "Soap out in men's room"}, notes="Notes.", photo="Photo.")
    r = run({"findings": [{"item_id": "CL-1", "severity": "low"}]}, a)
    assert with_consultant_severity(r, {"CL-1": "extreme"}, GOLF).findings[0].severity == "low"
