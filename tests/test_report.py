from datetime import datetime, timedelta

import pytest

from engine.guardrails import validate_triage
from engine.report import DECISIONS, build_report
from engine.review import VISIT_TZ
from engine.scoring import APPROVED, CONDITIONAL, REJECTED, score
from tests.helpers import GOLF, REG, audit

VISIT = datetime(2026, 12, 9, 10, 0, tzinfo=VISIT_TZ)
WOLF = REG.location("wolf-creek")


def report(marks=None, comments=None, raw=None, **kw):
    a = audit(marks or {}, comments=comments, notes="Notes here.", photo="Photo here.")
    return build_report(a, WOLF, GOLF, score(a, GOLF), validate_triage(raw or {}, a, GOLF), VISIT, **kw)


def test_all_pass_summary():
    r = report()
    assert r.summary == "15 of 15 scored items passed (100.0%, minimum 80%). No corrective actions are needed."
    assert r.actions == () and r.gaps == 0


def test_all_na_summary():
    assert "nothing to score" in report({i.id: "N/A" for i in GOLF.items}).summary


def test_summary_names_critical_items_first_and_counts_gaps():
    r = report({"SF-1": "Fail", "CL-1": "Fail", "OP-4": "N/A"}, comments={"SF-1": "Tag dated 03/2024"})
    assert r.summary == (
        "12 of 14 scored items passed (85.7%, minimum 80%). 1 item was marked N/A and left out of the score. "
        "1 critical item needs action first: Fire extinguishers charged and current. "
        "1 other item needs action: Restrooms clean and stocked. "
        "1 finding has no detail recorded and needs follow-up from the consultant.")


def test_summary_plurals():
    r = report({"CL-1": "Fail", "CL-2": "Fail", "OP-4": "N/A", "OP-3": "N/A"})
    assert "2 items were marked N/A" in r.summary and "2 other items need action" in r.summary
    assert "2 findings have no detail recorded and need follow-up" in r.summary


@pytest.mark.parametrize("sev,hours", [("low", 72), ("medium", 48), ("high", 24)])
def test_due_date_is_visit_time_plus_the_rule_deadline(sev, hours):
    r = report({"CL-1": "Fail"}, comments={"CL-1": "Soap out"},
               raw={"findings": [{"item_id": "CL-1", "severity": sev}]})
    assert r.actions[0].due_at == VISIT + timedelta(hours=hours)


def test_unrated_severity_has_no_due_date():
    r = report({"CL-1": "Fail"}, comments={"CL-1": "Soap out"})
    assert r.actions[0].due_at is None


def test_actions_sorted_by_urgency_then_checklist_order():
    raw = {"findings": [{"item_id": "CL-1", "severity": "low"}, {"item_id": "SG-1", "severity": "high"},
                        {"item_id": "CL-2", "severity": "high"}]}
    r = report({"CL-1": "Fail", "CL-2": "Fail", "SG-1": "Fail", "SF-2": "Fail", "OP-1": "Fail"}, raw=raw)
    assert [a.finding.item_id for a in r.actions] == ["SF-2", "CL-2", "SG-1", "CL-1", "OP-1"]
    assert r.actions[0].category == "Safety"


def test_decision_is_only_one_of_the_three_and_note_is_trimmed():
    assert DECISIONS == (APPROVED, CONDITIONAL, REJECTED)
    assert report(decision="Maybe").decision is None
    r = report(decision=APPROVED, decision_note="  ok to reopen  ")
    assert r.decision == APPROVED and r.decision_note == "ok to reopen"


def test_differs_from_rules():
    assert report({"SF-1": "Fail"}, decision=APPROVED).differs_from_rules
    assert not report({"SF-1": "Fail"}, decision=REJECTED).differs_from_rules
    assert not report({"SF-1": "Fail"}).differs_from_rules
    assert not report({i.id: "N/A" for i in GOLF.items}, decision=APPROVED).differs_from_rules


def test_trail_without_ai_records_why():
    t = report().ai
    assert t.model is None and t.error == "AI review not run."
