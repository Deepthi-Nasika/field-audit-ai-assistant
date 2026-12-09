from dataclasses import replace

from engine.scoring import APPROVED, CONDITIONAL, REJECTED, score
from tests.helpers import GOLF, audit


def test_all_pass_is_100_and_approved():
    r = score(audit(), GOLF)
    assert (r.passed, r.failed, r.na, r.pct) == (15, 0, 0, 100)
    assert r.suggested_status == APPROVED


def test_na_is_left_out_of_the_denominator():
    marks = {i: "N/A" for i in ["CL-1", "CL-2", "CL-3", "CL-4", "SG-1"]}
    r = score(audit(marks), GOLF)
    assert (r.passed, r.na, r.pct) == (10, 5, 100)          # not 10/15 = 66.7%
    assert r.suggested_status == APPROVED


def test_every_item_na_is_not_scorable_and_suggests_nothing():
    r = score(audit(default="N/A"), GOLF)
    assert r.pct is None and r.suggested_status is None
    assert "nothing to score" in r.reasons[0]
    assert all(c.pct is None for c in r.categories)          # no divide-by-zero anywhere


def test_one_non_critical_fail_is_conditional():
    r = score(audit({"SG-1": "Fail"}), GOLF)
    assert round(r.pct, 1) == 93.3
    assert r.suggested_status == CONDITIONAL
    assert [i.id for i in r.failed_items] == ["SG-1"]


def test_exactly_at_the_pass_mark_meets_it():
    r = score(audit({"CL-1": "Fail", "CL-2": "Fail", "CL-3": "Fail"}), GOLF)   # 12/15 = 80%
    assert r.pct == 80 and r.suggested_status == CONDITIONAL


def test_just_below_the_pass_mark_is_rejected():
    marks = {"CL-1": "Fail", "CL-2": "Fail", "CL-3": "Fail", "SG-1": "N/A"}    # 11/14 = 78.6%
    r = score(audit(marks), GOLF)
    assert round(r.pct, 1) == 78.6 and r.suggested_status == REJECTED
    assert "below" in r.reasons[0]


def test_critical_fail_is_rejected_even_with_a_high_score():
    r = score(audit({"SF-1": "Fail"}), GOLF)                                   # 93.3%
    assert r.suggested_status == REJECTED
    assert [i.id for i in r.critical_failed] == ["SF-1"]
    assert "critical" in r.reasons[0].lower()
    assert any("otherwise meet" in x for x in r.reasons)


def test_all_fail_is_zero_and_rejected():
    r = score(audit(default="Fail"), GOLF)
    assert r.pct == 0 and r.suggested_status == REJECTED


def test_unmarked_items_are_counted_but_not_scored():
    a = audit({"CL-1": None, "CL-2": None})
    r = score(a, GOLF)
    assert r.unmarked == 2 and r.passed == 13 and r.pct == 100


def test_category_scores_and_a_fully_na_category():
    marks = {i: "N/A" for i in ["SG-1", "SG-2", "SG-3"]}
    marks["CL-1"] = "Fail"
    r = score(audit(marks), GOLF)
    by = {c.category_id: c for c in r.categories}
    assert by["cleanliness"].pct == 75
    assert by["signage"].pct is None and by["signage"].na == 3
    assert by["safety"].pct == 100


def test_strict_pass_mark_uses_exact_arithmetic():
    strict = replace(GOLF, min_pass_pct=100.0)
    assert score(audit({"SG-1": "Fail"}), strict).suggested_status == REJECTED
    assert score(audit(), strict).suggested_status == APPROVED
    odd = replace(GOLF, min_pass_pct=70.0)
    marks = {i: "Fail" for i in ["CL-1", "CL-2", "CL-3"]}
    marks.update({i: "N/A" for i in ["CL-4", "SF-3", "SF-4", "SG-1", "SG-2"]})   # 7 pass, 3 fail, 5 N/A
    r = score(audit(marks), odd)
    assert r.pct == 70 and r.suggested_status == CONDITIONAL                     # exactly 70% meets a 70% mark
