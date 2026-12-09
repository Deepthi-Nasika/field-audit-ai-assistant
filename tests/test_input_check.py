import pytest

from engine.input_check import ITEM, NOTES, PHOTO, precheck, summarize, text_problem
from tests.helpers import ALL_IDS, GOLF, audit

NOTES_OK = "Floor looked a little dirty near the pro shop."   # vague, but that is the AI's call now
PHOTO_OK = "Photo of the pro shop floor."


@pytest.mark.parametrize("text", ["", "   ", "\n\t", None])
def test_empty_text_is_required(text):
    assert text_problem(text, "Notes from the visit") == "Notes from the visit is required."


@pytest.mark.parametrize("text", ["ok", "N/A", "none", "test", "-", "....", "Fine.", "aaaa aaaa aaaa", "Restroom"])
def test_placeholders_and_single_words_are_not_reviewable(text):
    assert "placeholder" in text_problem(text, "Photo description")


@pytest.mark.parametrize("text", [NOTES_OK, "Floor dirty", "Soap out", PHOTO_OK])
def test_short_or_vague_text_is_left_to_the_ai(text):
    # No word counts or wording rules any more: the AI review judges specificity.
    assert text_problem(text, "Notes from the visit") is None


def test_complete_input_has_no_gaps():
    assert precheck(audit(notes=NOTES_OK, photo=PHOTO_OK), GOLF) == []


def test_every_unmarked_item_and_missing_text_is_listed():
    gaps = precheck(audit({"CL-1": None, "OP-4": None}, notes="", photo="n/a"), GOLF)
    assert [(g.field, g.item_id) for g in gaps] == [(ITEM, "CL-1"), (ITEM, "OP-4"), (NOTES, None), (PHOTO, None)]
    assert gaps[0].message == "Needs a mark."


def test_na_counts_as_marked():
    assert precheck(audit(default="N/A", notes=NOTES_OK, photo=PHOTO_OK), GOLF) == []


def test_empty_form_lists_everything():
    gaps = precheck(audit(default=None), GOLF)
    assert sum(g.field == ITEM for g in gaps) == len(ALL_IDS) and len(gaps) == len(ALL_IDS) + 2


def test_summary_line():
    gaps = precheck(audit({"CL-1": None}, notes="", photo=PHOTO_OK), GOLF)
    assert summarize(gaps, 15) == "1 of 15 checklist items still need a mark; Notes from the visit is required."
    assert summarize([], 15) == ""
