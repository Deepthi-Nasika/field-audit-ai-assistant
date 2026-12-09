from pathlib import Path

from streamlit.testing.v1 import AppTest

from engine.registry import load_registry
from tests.helpers import fake_ai

APP = Path(__file__).resolve().parent.parent / "app.py"
REG = load_registry()
WOLF = REG.location("wolf-creek")
WOLF_ITEMS = [i.id for i in REG.standard(WOLF.type_id, "full_audit").items]

GOOD_NOTES = ("Arrived 10:00am. Clubhouse floors clean and dry. Check-in was quick, "
              "staff greeted me within a minute. Cart paths clear.")
GOOD_PHOTO = "Photo of the cart barn wall: red extinguisher mounted by the door, tag dated 03/2024."
VAGUE_NOTES = "Floor looked a little dirty near the pro shop."


def fresh() -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    assert not at.exception
    return at


def mark_all(at, loc_id="wolf-creek", items=WOLF_ITEMS, mark="Pass"):
    for i in items:
        at.radio(key=f"mark_{loc_id}_full_audit_{i}").set_value(mark)
    return at


def review_button(at):
    return next(b for b in at.button if b.label == "Review input")


GUIDE = "How to use this demo"


def sections(at):
    """The checklist sections, without the how-to guide expander."""
    return [e for e in at.expander if e.label != GUIDE]


def text(at):
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [i.value for i in at.info]
                    + [w.value for w in at.warning])


def no_dialog(at):
    return not any(b.label == "Done" for b in at.button) and not at.checkbox


def boxes(at):
    return len(at.info) + len(at.warning) + len(at.success) + len(at.error)


def complete(at):
    mark_all(at)
    at.text_area(key="notes_wolf-creek_full_audit").set_value(GOOD_NOTES)
    at.text_area(key="photo_wolf-creek_full_audit").set_value(GOOD_PHOTO)
    at.run()
    return at


# ---- defaults and layout -------------------------------------------------

def test_defaults_to_golf_club_and_wolf_creek():
    at = fresh()
    assert at.selectbox(key="type_id").value == "golf_club"
    assert at.selectbox(key="location_id").value == "wolf-creek"
    assert any("3000 Union Rd SW" in m.value for m in at.markdown)


def test_no_sample_section():
    at = fresh()
    assert [s.key for s in at.selectbox] == ["type_id", "standard_id", "location_id"]
    assert not any("sample" in m.value.lower() and "start from" in m.value.lower() for m in at.markdown)


def test_required_markers_and_no_optional_label_on_checklist():
    at = fresh()
    heads = [s.value for s in at.subheader]
    assert any("Checklist" in h and "*" in h for h in heads)
    assert any("Notes" in h and "*" in h for h in heads)
    assert not any("Checklist" in h and "optional" in h.lower() for h in heads)
    assert any(t.label.startswith("Notes from the visit") and t.label.endswith("*") for t in at.text_area)
    assert any(t.label.startswith("Photo description") and t.label.endswith("*") for t in at.text_area)


def test_marks_are_pass_fail_na_with_no_default():
    at = fresh()
    r = at.radio(key="mark_wolf-creek_full_audit_CL-1")
    assert list(r.options) == ["Pass", "Fail", "N/A"]
    assert r.value is None
    assert len([x for x in at.radio]) == len(WOLF_ITEMS)


# ---- free checks when Review is clicked -----------------------------------

def test_review_button_is_always_clickable_and_its_tooltip_says_what_is_left():
    at = fresh()
    b = review_button(at)
    assert not b.disabled
    assert "15 of 15 checklist items still need a mark" in b.help
    assert "Notes from the visit is required" in b.help and "Photo description is required" in b.help


def test_tooltip_shrinks_as_you_finish():
    at = mark_all(fresh(), items=WOLF_ITEMS[:-1]).run()
    assert "1 of 15 checklist items" in review_button(at).help


def test_blank_form_shows_nothing_until_review_is_clicked():
    at = fresh()
    assert boxes(at) == 0 and not any("Needs a mark" in c.value for c in at.caption)
    assert all(not e.proto.expanded for e in sections(at))


def test_clicking_review_on_a_blank_form_shows_what_is_missing_in_place_without_an_ai_call(monkeypatch):
    calls = fake_ai(monkeypatch, {})
    at = fresh()
    review_button(at).click().run()
    assert not calls
    assert all(e.proto.expanded for e in sections(at))            # every section has unmarked items
    assert sum("Needs a mark" in c.value for c in at.caption) == 15
    t = text(at)
    assert "Notes from the visit is required" in t and "Photo description is required" in t
    assert "Before the review can run" in t
    assert not any(b.label == "Generate compliance assessment" for b in at.button)


def test_only_sections_with_unmarked_items_open():
    at = mark_all(fresh(), items=[i for i in WOLF_ITEMS if i != "SG-2"])
    at.text_area(key=NOTES).set_value(GOOD_NOTES)
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO)
    at.run()
    review_button(at).click().run()
    assert [e.label for e in sections(at) if e.proto.expanded] == ["Signage"]
    assert any("Needs a mark" in c.value for c in sections(at)[2].caption)


def test_missing_notes_clear_live_once_written():
    at = mark_all(fresh())
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO).run()
    review_button(at).click().run()
    assert "Notes from the visit is required" in text(at)
    at.text_area(key=NOTES).set_value(GOOD_NOTES).run()
    assert "Notes from the visit is required" not in text(at)


def test_placeholder_photo_is_caught_by_the_free_check():
    at = mark_all(fresh())
    at.text_area(key=NOTES).set_value(GOOD_NOTES)
    at.text_area(key=PHOTO).set_value("n/a").run()
    review_button(at).click().run()
    assert "Photo description reads like a placeholder" in text(at)


def test_na_counts_as_marked():
    at = mark_all(fresh(), mark="N/A")
    at.text_area(key=NOTES).set_value(GOOD_NOTES)
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO)
    at.run()
    review_button(at).click().run()
    assert any(b.label == "Generate compliance assessment" for b in at.button)


# ---- review then generate ------------------------------------------------

def test_review_shows_the_draft_and_generate_waits_for_a_decision():
    at = mark_all(fresh())
    at.radio(key="mark_wolf-creek_full_audit_SF-1").set_value("Fail")
    at.radio(key="mark_wolf-creek_full_audit_OP-4").set_value("N/A")
    at.text_input(key="cmt_wolf-creek_full_audit_SF-1").set_value("Cart barn tag dated 03/2024.")
    at.text_area(key=NOTES).set_value(GOOD_NOTES)
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO)
    at.run()
    review_button(at).click().run()
    assert any(s.value == "Draft compliance assessment" for s in at.subheader)
    assert [m.value for m in at.metric] == ["92.9%", "13", "1", "1"]
    gen = next(b for b in at.button if b.label == "Generate compliance assessment")
    assert gen.disabled and "Choose your decision" in gen.help
    at.radio(key="decision_wolf-creek_full_audit").set_value("Rejected").run()
    gen = next(b for b in at.button if b.label == "Generate compliance assessment")
    assert not gen.disabled
    gen.click().run()
    assert not at.exception
    assert any(s.value == "Compliance assessment" for s in at.subheader)
    assert not any(s.value == "Draft compliance assessment" for s in at.subheader)


def test_no_generate_button_before_review():
    at = complete(fresh())
    assert not any(b.label == "Generate compliance assessment" for b in at.button)


def test_editing_after_review_hides_the_review():
    at = complete(fresh())
    review_button(at).click().run()
    assert any(b.label == "Generate compliance assessment" for b in at.button)
    at.radio(key="mark_wolf-creek_full_audit_CL-1").set_value("Fail").run()
    assert not any(b.label == "Generate compliance assessment" for b in at.button)
    assert not review_button(at).disabled  # still ready, must review again


# ---- franchise types and locations --------------------------------------

def test_choosing_a_type_changes_location_and_standards():
    at = fresh()
    at.selectbox(key="type_id").select("quick_service_restaurant").run()
    assert not at.exception
    assert at.selectbox(key="location_id").value == "sample-qsr"
    assert any("Quick-Service Restaurant Brand" in c.value for c in at.caption)
    assert at.radio(key="mark_sample-qsr_full_audit_FS-1")  # QSR-only item
    assert len(at.radio) == len(REG.standards_for_type("quick_service_restaurant")[0].items)


def test_location_list_only_shows_that_types_locations():
    at = fresh()
    # AppTest reports the display labels (format_func output), not the ids
    assert list(at.selectbox(key="location_id").options) == [
        "Wolf Creek Golf Club", "Sample Golf Course (demo location)"]
    at.selectbox(key="type_id").select("fitness_studio").run()
    assert list(at.selectbox(key="location_id").options) == ["Sample Fitness Studio (demo location)"]


def test_each_location_keeps_its_own_draft():
    at = fresh()
    at.radio(key="mark_wolf-creek_full_audit_CL-1").set_value("Fail")
    at.text_area(key="notes_wolf-creek_full_audit").set_value(GOOD_NOTES).run()
    at.selectbox(key="type_id").select("fitness_studio").run()
    assert at.radio(key="mark_sample-fitness_full_audit_SF-1").value is None  # fresh form
    at.selectbox(key="type_id").select("golf_club").run()
    assert at.selectbox(key="location_id").value == "wolf-creek"
    assert at.radio(key="mark_wolf-creek_full_audit_CL-1").value == "Fail"
    assert at.text_area(key="notes_wolf-creek_full_audit").value == GOOD_NOTES


def test_other_location_of_same_type_does_not_inherit_input():
    at = fresh()
    at.radio(key="mark_wolf-creek_full_audit_CL-1").set_value("Pass").run()
    at.selectbox(key="location_id").select("sample-golf").run()
    assert at.radio(key="mark_sample-golf_full_audit_CL-1").value is None


# ---- scoring standard dropdown -------------------------------------------

def test_scoring_standard_dropdown_sits_beside_franchise_type():
    at = fresh()
    assert [s.label for s in at.selectbox] == ["Franchise type", "Scoring standard", "Field location"]
    cols = at.columns
    assert [c.children[0].label for c in cols[:2]] == ["Franchise type", "Scoring standard"]


def test_scoring_standard_defaults_and_lists_the_types_standard():
    at = fresh()
    sel = at.selectbox(key="standard_id")
    assert sel.value == "full_audit"
    assert list(sel.options) == ["Full Audit"]


def test_changing_type_resets_the_standard_to_that_types():
    at = fresh()
    at.selectbox(key="type_id").select("quick_service_restaurant").run()
    assert not at.exception
    assert at.selectbox(key="standard_id").value == "full_audit"
    assert list(at.selectbox(key="standard_id").options) == ["Full Audit"]


def _two_standards(monkeypatch):
    """Offer Golf Club two standards without touching the repo's files."""
    import dataclasses

    import streamlit as st

    import engine.registry as er

    real = er.load_registry()
    golf = real.standards_for_type("golf_club")[0]
    spot = dataclasses.replace(
        golf, standard_id="spot_check", standard_name="Spot Check",
        brand="Sample Spot-Check Brand (illustrative)", categories=golf.categories[:1],
    )
    patched = dataclasses.replace(real, standards=real.standards + (spot,))
    monkeypatch.setattr(er, "load_registry", lambda *a, **k: patched)
    st.cache_resource.clear()


def test_second_standard_changes_the_checklist_and_scoring_caption(monkeypatch):
    _two_standards(monkeypatch)
    at = fresh()
    assert list(at.selectbox(key="standard_id").options) == ["Full Audit", "Spot Check"]
    assert len(at.radio) == 15
    at.selectbox(key="standard_id").select("spot_check").run()
    assert not at.exception
    assert len(at.radio) == 4  # Cleanliness only
    assert any("Sample Spot-Check Brand" in c.value for c in at.caption)


def test_each_standard_keeps_its_own_draft(monkeypatch):
    _two_standards(monkeypatch)
    at = fresh()
    at.radio(key="mark_wolf-creek_full_audit_CL-1").set_value("Fail").run()
    at.selectbox(key="standard_id").select("spot_check").run()
    assert at.radio(key="mark_wolf-creek_spot_check_CL-1").value is None
    at.selectbox(key="standard_id").select("full_audit").run()
    assert at.radio(key="mark_wolf-creek_full_audit_CL-1").value == "Fail"


def test_changing_type_away_from_a_non_default_standard_does_not_crash(monkeypatch):
    _two_standards(monkeypatch)
    at = fresh()
    at.selectbox(key="standard_id").select("spot_check").run()
    at.selectbox(key="type_id").select("fitness_studio").run()
    assert not at.exception
    assert at.selectbox(key="standard_id").value == "full_audit"


# ---- collapsed checklist ---------------------------------------------------

def test_all_checklist_sections_start_collapsed():
    at = fresh()
    assert len(sections(at)) == 4
    assert all(not e.proto.expanded for e in sections(at))


# ---- AI feedback in place ---------------------------------------------------

NOTES = "notes_wolf-creek_full_audit"
PHOTO = "photo_wolf-creek_full_audit"

VAGUE_REPLY = {
    "field_feedback": [
        {"field": "notes", "quote": "a little dirty near the pro shop",
         "suggestion": "Say what was on the floor (for example, mud or a spill) and how large the area was."},
        {"field": "item", "item_id": "CL-2", "quote": "Floor looked a little dirty",
         "suggestion": "Specify which floor (for example, the clubhouse lobby)."},
        # the AI wrongly pins a photo point on a Safety item: it must show under the photo only
        {"field": "item", "item_id": "SF-1", "quote": "red extinguisher mounted by the door",
         "suggestion": "Add the tag date shown in the photo."},
    ],
    "consistency_flags": [{"item_id": "OP-2", "quote": "Check-in was quick",
                           "note": "Worth double-checking against the Fail mark."}],
}


def vague_form(at):
    mark_all(at)
    at.radio(key="mark_wolf-creek_full_audit_CL-2").set_value("Fail")
    at.text_input(key="cmt_wolf-creek_full_audit_CL-2").set_value("Floor looked a little dirty")
    at.text_area(key=NOTES).set_value(VAGUE_NOTES)
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO)
    at.run()
    return at


def test_complete_good_input_shows_no_boxes():
    at = complete(fresh())
    assert boxes(at) == 0 and no_dialog(at) and not review_button(at).help


def test_vague_input_gets_ai_feedback_next_to_the_field_and_its_section_opens(monkeypatch):
    calls = fake_ai(monkeypatch, VAGUE_REPLY)
    at = vague_form(fresh())
    review_button(at).click().run()
    assert len(calls) == 1 and no_dialog(at)
    assert [e.label for e in sections(at) if e.proto.expanded] == ["Cleanliness"]
    clean = sections(at)[0]
    assert any(i.value == '*"Floor looked a little dirty"*  \nSpecify which floor (for example, the clubhouse lobby).'
               for i in clean.warning)
    assert any(i.value == '*"a little dirty near the pro shop"*  \nSay what was on the floor (for example, '
               "mud or a spill) and how large the area was." for i in at.main.warning)
    assert "review 1 of 2" in text(at)


def test_a_photo_point_shows_once_under_the_photo_never_in_a_checklist_section(monkeypatch):
    fake_ai(monkeypatch, VAGUE_REPLY)
    at = vague_form(fresh())
    review_button(at).click().run()
    photo_boxes = [i.value for i in at.warning if "tag date" in i.value]
    assert len(photo_boxes) == 1
    assert not any("tag date" in i.value for e in sections(at) for i in e.warning)
    assert not sections(at)[1].proto.expanded            # Safety stays closed
    assert not any(b.label == "Generate compliance assessment" for b in at.button)


def test_unchanged_second_click_is_blocked_until_the_field_is_edited(monkeypatch):
    calls = fake_ai(monkeypatch, VAGUE_REPLY)
    at = vague_form(fresh())
    review_button(at).click().run()
    review_button(at).click().run()
    assert len(calls) == 1                                    # no new call for unchanged input
    assert not any(s.value == "Draft compliance assessment" for s in at.subheader)
    assert "Vague input can't be kept as it is" in text(at)


def test_editing_a_field_clears_its_note_and_review_runs_again(monkeypatch):
    calls = fake_ai(monkeypatch, VAGUE_REPLY, {"field_feedback": []})
    at = vague_form(fresh())
    review_button(at).click().run()
    at.text_area(key=NOTES).set_value("Mud and grass clippings across about 2 square metres by the pro shop door at 10:15am.").run()
    assert not any("what was on the floor" in i.value for i in at.warning)    # edited field: note gone
    assert any("which floor" in i.value for i in sections(at)[0].warning)      # untouched field: note stays
    at.text_input(key="cmt_wolf-creek_full_audit_CL-2").set_value("Clubhouse lobby floor muddy by the door").run()
    assert not any("which floor" in i.value for i in at.warning)
    assert any("tag date" in i.value for i in at.warning)                    # the photo is still unedited
    at.text_area(key=PHOTO).set_value(GOOD_PHOTO + " Tag dated 11/2026.").run()
    assert "All the suggested fields have been edited" in text(at)
    review_button(at).click().run()
    assert len(calls) == 2 and "2 square metres" in calls[1][1]["content"]
    assert any(s.value == "Draft compliance assessment" for s in at.subheader)


def test_fail_with_no_comment_gets_a_rule_note_even_without_ai():
    at = complete(fresh())
    at.radio(key="mark_wolf-creek_full_audit_SG-1").set_value("Fail").run()
    review_button(at).click().run()
    assert [e.label for e in sections(at) if e.proto.expanded] == ["Signage"]
    assert any(i.value.startswith("Nothing is written for this Fail yet.") and "for example, gate 3" in i.value
               for i in sections(at)[2].warning)
    assert "built-in checks only" in text(at)
    review_button(at).click().run()
    assert not any(s.value == "Draft compliance assessment" for s in at.subheader)   # must write it first
    at.text_input(key="cmt_wolf-creek_full_audit_SG-1").set_value("Entrance sign letter missing, left side").run()
    review_button(at).click().run()
    assert any(s.value == "Draft compliance assessment" for s in at.subheader)


def test_no_popup_and_no_keep_as_written_option_anywhere(monkeypatch):
    fake_ai(monkeypatch, VAGUE_REPLY)
    at = vague_form(fresh())
    assert no_dialog(at)
    review_button(at).click().run()
    assert no_dialog(at) and "Keep as written" not in text(at)


# ---- how-to guide and example visit -------------------------------------------

def guide(at):
    return next(e for e in at.expander if e.label == GUIDE)


def example_button(at):
    return next((b for b in at.button if b.label == "Load example visit"), None)


def test_guide_lives_in_the_sidebar_closed_until_opened():
    at = fresh()
    g = next(e for e in at.sidebar.expander if e.label == GUIDE)
    assert not g.proto.expanded and "Click Review input" in g.markdown[0].value
    assert "unchanged" not in g.markdown[0].value          # no "keep it as it is" path any more
    assert not any(e.label == GUIDE for e in at.main.expander)
    assert "Open the sidebar" in text(at)


def test_example_visit_fills_the_form_and_the_ai_asks_about_the_vague_note(monkeypatch):
    calls = fake_ai(monkeypatch, VAGUE_REPLY)
    at = fresh()
    example_button(at).click().run()
    assert not at.exception
    assert at.radio(key="mark_wolf-creek_full_audit_CL-2").value == "Fail"
    assert at.radio(key="mark_wolf-creek_full_audit_OP-4").value == "Pass"          # unlisted items: Pass
    assert at.text_input(key="cmt_wolf-creek_full_audit_CL-2").value == "Floor looked a little dirty"
    assert at.text_area(key=NOTES).value.startswith("Visited 9:30-11:00am")
    review_button(at).click().run()
    assert len(calls) == 1
    assert any('"Floor looked a little dirty"' in w.value for w in sections(at)[0].warning)


def test_example_replaces_earlier_input_and_restarts_the_review(monkeypatch):
    fake_ai(monkeypatch, {})
    at = complete(fresh())
    review_button(at).click().run()
    assert any(s.value == "Draft compliance assessment" for s in at.subheader)
    example_button(at).click().run()
    assert not any(s.value == "Draft compliance assessment" for s in at.subheader)   # new input, new review
    assert at.text_area(key=NOTES).value.startswith("Visited 9:30-11:00am")


def test_types_without_an_example_show_no_button():
    at = fresh()
    at.selectbox(key="type_id").set_value("fitness_studio").run()
    assert not at.exception and example_button(at) is None and guide(at)
