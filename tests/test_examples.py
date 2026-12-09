import pytest

from engine.examples import load_example
from tests.helpers import GOLF, REG


def test_the_shipped_golf_example_matches_its_standard():
    ex = load_example(GOLF)
    assert set(ex.marks) == {i.id for i in GOLF.items}
    assert [k for k, v in ex.marks.items() if v == "Fail"] == ["CL-1", "CL-2"]
    assert ex.comments["CL-2"] == "Floor looked a little dirty" and ex.notes and ex.photo


def test_no_example_for_a_standard_gives_none(tmp_path):
    (tmp_path / "ex.yaml").write_text("other/thing:\n  marks: {}\n")
    assert load_example(GOLF, tmp_path / "ex.yaml") is None
    (tmp_path / "empty.yaml").write_text("")
    assert load_example(GOLF, tmp_path / "empty.yaml") is None


def test_unknown_items_or_marks_are_refused(tmp_path):
    p = tmp_path / "ex.yaml"
    p.write_text("golf_club/full_audit:\n  marks: {XX-9: Fail}\n")
    with pytest.raises(ValueError, match="XX-9"):
        load_example(GOLF, p)
    p.write_text("golf_club/full_audit:\n  marks: {CL-1: Broken}\n")
    with pytest.raises(ValueError, match="Broken"):
        load_example(GOLF, p)


def test_minimal_example_marks_everything_pass(tmp_path):
    p = tmp_path / "ex.yaml"
    p.write_text("golf_club/full_audit:\n  notes: Quick visit.\n")
    ex = load_example(GOLF, p)
    assert set(ex.marks.values()) == {"Pass"} and ex.notes == "Quick visit." and ex.photo == ""
