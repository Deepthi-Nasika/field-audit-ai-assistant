import json
from datetime import datetime

import pytest

from engine.guardrails import validate_triage
from engine.issue import (GAP_TEXT, NO_DEADLINE_TEXT, SCHEMA, SECTIONS, build_record, content_hash, file_stem,
                          franchisee_report, to_json_bytes)
from engine.pdf_report import build_pdf, clean
from engine.places import parse_details
from engine.report import build_report
from engine.review import VISIT_TZ
from engine.review_themes import CustomerFeedback, validate_themes
from engine.scoring import score
from tests.helpers import GOLF, REG, audit, place_json

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=VISIT_TZ)
WOLF = REG.location("wolf-creek")
ACTION = {"what_to_fix": "Restock soap in the men's restroom.", "steps": ["Refill the dispenser.", "Add it to the hourly check."],
          "done_when": "Every dispenser has soap at the next check."}


def make(marks=None, comments=None, raw=None, decision="Conditional / Action Required", note="", customers=None, **kw):
    a = audit(marks or {}, comments=comments, notes="Soap dispenser was empty in the men's restroom.",
              photo="Photo of the empty dispenser.")
    rep = build_report(a, WOLF, GOLF, score(a, GOLF), validate_triage(raw or {}, a, GOLF), NOW, decision, note,
                       customers=customers)
    return build_record(rep, a, version=kw.pop("version", 1), issued_at=NOW, record_id="ABC123", **kw), a


def test_no_decision_means_it_cannot_be_issued():
    with pytest.raises(ValueError, match="chooses a decision"):
        make(decision=None)


def test_record_has_the_decision_score_and_who_decided():
    rec, _ = make({"CL-1": "Fail"}, {"CL-1": "Soap out at 10am"}, note="Restocked on site.")
    res = rec["result"]
    assert rec["schema"] == SCHEMA and rec["record_id"] == "ABC123" and rec["version"] == 1
    assert res["decision"] == "Conditional / Action Required" and res["decided_by"] == "field consultant"
    assert res["score_pct"] == 93.3 and res["rules_suggested"] == "Conditional / Action Required"
    assert res["decision_note"] == "Restocked on site." and not res["differs_from_rules"]
    assert rec["visit_text"] == "Wed 09 Dec 2026, 10:00 AM ET"


def test_overriding_the_rules_is_recorded():
    rec, _ = make({"SF-1": "Fail"}, decision="Approved")
    assert rec["result"]["differs_from_rules"] and rec["result"]["rules_suggested"] == "Rejected"


def test_actions_carry_evidence_deadline_and_where_the_wording_came_from():
    raw = {"findings": [{"item_id": "CL-1", "severity": "medium", "evidence": ["Soap dispenser was empty"], **ACTION}]}
    rec, _ = make({"CL-1": "Fail"}, raw=raw)
    a = rec["actions"][0]
    assert a["evidence"] == ["Soap dispenser was empty"] and a["detail_recorded"]
    assert a["deadline_hours"] == 48 and a["due_text"] == "Within 48 hours: by Fri 11 Dec 2026, 10:00 AM ET"
    assert a["action_wording"] == "AI draft, checked" and a["severity_set_by"] == "AI suggestion"
    assert a["standard"] == GOLF.item("CL-1").standard


def test_gaps_and_unrated_items_are_marked_for_the_consultant():
    rec, _ = make({"SG-1": "Fail"})
    a = rec["actions"][0]
    assert not a["detail_recorded"] and a["due_text"] == NO_DEADLINE_TEXT
    assert rec["trail"]["findings_without_detail"] == 1


def test_internal_flags_and_raw_input_are_kept_for_the_audit_trail():
    raw = {"consistency_flags": [{"item_id": "CL-2", "quote": "Soap dispenser was empty", "note": "Check the mark."}]}
    rec, a = make({"CL-1": "Fail"}, {"CL-1": "Soap out"}, raw=raw)
    assert rec["internal"]["consistency_flags"][0]["item_id"] == "CL-2"
    assert rec["internal"]["checklist"]["CL-1"] == {"mark": "Fail", "comment": "Soap out"}
    assert rec["internal"]["input_fingerprint"] == a.fingerprint()


def test_hash_detects_any_change():
    rec, _ = make({"CL-1": "Fail"})
    assert rec["sha256"] == content_hash(rec)
    tampered = json.loads(to_json_bytes(rec))
    tampered["result"]["decision"] = "Approved"
    assert content_hash(tampered) != rec["sha256"]


def test_versions_and_supersedes():
    rec, _ = make(version=2, supersedes="OLD999")
    assert rec["version"] == 2 and rec["supersedes"] == "OLD999"
    assert file_stem(rec) == "compliance-assessment_wolf-creek_2026-12-09_ABC123_v2"


def test_json_round_trips():
    rec, _ = make({"CL-1": "Fail"})
    assert json.loads(to_json_bytes(rec)) == rec


def test_customer_feedback_goes_into_the_record():
    place = parse_details(place_json([(2, 5, "Restrooms were dirty.")]))
    reviews = list(place.reviews)
    themes = validate_themes({"themes": [{"category_id": "cleanliness", "summary": "A customer mentioned dirty restrooms.",
                                          "mentions": [{"review": "R1", "quote": "Restrooms were dirty"}]}]}, reviews, GOLF)
    cf = CustomerFeedback("ok", place=place, recent=tuple(reviews), themes=tuple(themes.themes))
    rec, _ = make({"CL-1": "Fail"}, customers=cf)
    assert rec["customers"]["themes"][0]["mentions"][0]["quote"] == "Restrooms were dirty"
    assert "never change a mark" in rec["customers"]["weight_note"]


# ---- PDF -------------------------------------------------------------------

def pdf_text(rec):
    return build_pdf(rec, compress=False).decode("latin-1")


def test_pdf_is_a_pdf_with_the_key_content():
    raw = {"findings": [{"item_id": "CL-1", "severity": "medium", "evidence": ["Soap dispenser was empty"], **ACTION}]}
    rec, _ = make({"CL-1": "Fail"}, raw=raw, note="Restocked on site.")
    data = build_pdf(rec)
    assert data[:5] == b"%PDF-" and len(data) > 1500
    t = pdf_text(rec)
    for phrase in ("Compliance Assessment", "Audit status: Conditional / Action Required", "Score: 93.3% \\(minimum 80%\\)",   # PDF strings escape ( )
                   "Restocked on site.", "Contents", "1. Summary", "2. Severity/risk classification per audit category",
                   "3. Consultant observations", "4. Corrective action plan", "5. How this report was made",
                   "Within 48 hours", "Restock soap in the men", "Record ABC123", "Medium"):
        assert phrase in t, phrase
    for hidden in (rec["sha256"], "SHA-256", "openai", "AI ", "triage-v", "2026-12-sample-1", "(illustrative)",
                   "Pass 14", "Done when", "Decided by"):
        assert hidden not in t, hidden


def test_pdf_handles_gaps_no_fails_and_unusual_characters():
    rec, _ = make({"SG-1": "Fail"}, {"SG-1": "Sign ★ cracked — “left side”"})
    t = pdf_text(rec)
    assert GAP_TEXT not in t                      # the comment counts as recorded detail
    assert "-star" in t and "left side" in t
    gap, _ = make({"SG-1": "Fail"})               # no comment, nothing in the notes about signage
    assert GAP_TEXT in pdf_text(gap)
    ok, _ = make(decision="Approved")
    assert "No items were marked Fail" in pdf_text(ok)


def test_pdf_without_google_data_has_no_customer_column():
    rec, _ = make()
    t = pdf_text(rec)
    assert "5. How this report was made" in t and "What customers are saying" not in t


# ---- the franchisee's view ------------------------------------------------------

def customers(themes=(), status="ok"):
    place = parse_details(place_json([(2, 5, "Restrooms were dirty."), (3, 6, "Waited ages at check-in. Parking was full.")]))
    reviews = list(place.reviews)
    got = validate_themes({"themes": list(themes)}, reviews, GOLF)
    return CustomerFeedback(status, "Google reviews are unavailable right now." if status != "ok" else "",
                            place=place, recent=tuple(reviews), themes=tuple(got.themes))


DIRTY = {"category_id": "cleanliness", "summary": "A customer mentioned dirty restrooms.",
         "mentions": [{"review": "R1", "quote": "Restrooms were dirty"}]}
PARKING = {"category_id": "none", "summary": "A customer mentioned parking.",
           "mentions": [{"review": "R2", "quote": "Parking was full"}]}


def row(v, name):
    return next(r for r in v["categories"] if r["category"] == name)


def test_view_has_the_five_sections_in_order_and_score_without_counts():
    raw = {"findings": [{"item_id": "CL-1", "severity": "medium", **ACTION}]}
    rec, _ = make({"CL-1": "Fail"}, {"CL-1": "Soap empty at 10:15am"}, raw=raw, note="Restocked.")
    v = franchisee_report(rec)
    assert v["sections"] == SECTIONS and SECTIONS[1] == "Severity/risk classification per audit category"
    assert v["score"] == "93.3% (minimum 80%)" and v["decision_note"] == "Restocked."
    assert v["standard"] == "Golf Club · Full Audit · Sample Golf Club Brand"
    assert v["summary"] == "14 of 15 scored items passed (93.3%, minimum 80%)."
    assert v["summary_actions"][0].startswith("Restrooms clean and stocked: due by")
    assert "AI" not in v["how_made"] and "in person" in v["how_made"]


def test_risk_per_category_is_the_highest_severity_of_its_fails():
    raw = {"findings": [{"item_id": "CL-1", "severity": "low", **ACTION}, {"item_id": "CL-2", "severity": "high", **ACTION}]}
    rec, _ = make({"CL-1": "Fail", "CL-2": "Fail", "SF-1": "Fail"},
                  {"CL-1": "Soap empty", "CL-2": "Spill by the door", "SF-1": "Extinguisher tag expired"}, raw=raw)
    v = franchisee_report(rec)
    assert row(v, "Cleanliness")["risk"] == "High"
    assert row(v, "Cleanliness")["consultant_notes"] == ["Spill by the door", "Soap empty"]   # most severe first
    assert row(v, "Safety")["risk"] == "Critical"           # SF-1 is critical by the standard's rule
    assert row(v, "Signage")["risk"] == "None" and row(v, "Signage")["consultant_notes"] == ["No issues noted"]
    actions = {a["problem"]: a for a in v["actions"]}
    assert actions["Restrooms clean and stocked"]["severity"] == "Low"
    assert set(v["actions"][0]) == {"number", "problem", "category", "detail", "severity", "what_to_do", "by_when", "steps"}


def test_unrated_fail_and_missing_detail_are_marked_to_be_confirmed():
    rec, _ = make({"SG-1": "Fail"})                       # no AI severity, no comment
    v = franchisee_report(rec)
    assert row(v, "Signage")["risk"] == "To be confirmed"
    assert row(v, "Signage")["consultant_notes"] == [GAP_TEXT]
    a = v["actions"][0]
    assert a["severity"] == "To be confirmed" and GAP_TEXT in a["detail"]


def test_customer_comments_sit_in_their_category_with_other_comments_last():
    rec, _ = make({"CL-1": "Fail"}, customers=customers([DIRTY, PARKING]))
    v = franchisee_report(rec)
    assert v["show_customers"]
    assert row(v, "Cleanliness")["customers"] == ["A customer mentioned dirty restrooms. (1 review)"]
    assert row(v, "Safety")["customers"] == ["No comments"]
    assert v["categories"][-1]["category"] == "Other comments"
    assert v["categories"][-1]["customers"] == ["A customer mentioned parking. (1 review)"]
    assert "not by your field consultant" in v["reviews_note"] and "at most 5 reviews" in v["reviews_note"]


def test_no_reviews_or_unavailable_google_is_said_plainly():
    none_found = franchisee_report(make(customers=customers())[0])
    assert all(r["customers"] == ["No comments"] for r in none_found["categories"])
    assert none_found["categories"][-1]["category"] != "Other comments"
    down = franchisee_report(make(customers=customers(status="unavailable"))[0])
    assert all(r["customers"] == ["Not available"] for r in down["categories"])
    assert down["reviews_note"] == "Google reviews are unavailable right now."
    absent = franchisee_report(make()[0])
    assert not absent["show_customers"] and absent["reviews_note"] == ""


def test_all_na_is_not_scorable():
    marks = {i.id: "N/A" for i in GOLF.items}
    v = franchisee_report(make(marks, decision="Approved")[0])
    assert v["score"].startswith("Not scorable") and not v["summary_actions"]


def test_the_compliance_record_still_keeps_the_ai_trail():
    rec, _ = make({"CL-1": "Fail"}, {"CL-1": "Soap empty"})
    assert "AI assistant" in rec["trail"]["how_it_was_made"] and rec["sha256"] == content_hash(rec)
    assert rec["actions"][0]["comment"] == "Soap empty"


def test_clean_keeps_zeros_and_swaps_unprintable_characters():
    assert clean(0) == "0" and clean(None) == ""
    assert clean("4★ “ok” — fine…") == '4-star "ok" - fine...'


def test_pdf_moves_a_block_that_would_split_to_the_next_page():
    from fpdf import FPDF
    from engine.pdf_report import _keep
    pdf = FPDF(); pdf.add_page()
    pdf.set_y(pdf.page_break_trigger - 10)
    _keep(pdf, 5)
    assert pdf.page == 1                      # fits: stays on this page
    _keep(pdf, 20)
    assert pdf.page == 2 and pdf.get_y() < 30  # would split: starts at the top of a new page
