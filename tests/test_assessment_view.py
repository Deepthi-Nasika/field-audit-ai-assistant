"""The draft compliance assessment, driven through the real app with a fake Groq."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from assessment_view import SESSION_CALL_CAP
from engine.llm import GroqError
from engine.places import PlacesError
from tests.helpers import ALL_IDS, GOLF, fake_ai, fake_places, place_json

APP = Path(__file__).resolve().parent.parent / "app.py"
NOTES = ("Arrived 10:00am. Soap dispenser was empty in the men's restroom by the pro shop. "
         "Check-in was quick and staff greeted me within a minute.")
PHOTO = "Photo of the restroom sink with an empty soap dispenser and a dated extinguisher tag."
K = "wolf-creek_full_audit"
DRAFT = "Draft compliance assessment"


def button(at, label):
    return next((b for b in at.button if b.label == label), None)


def has_draft(at):
    return any(s.value == DRAFT for s in at.subheader)


def to_draft(marks=None, comments=None, notes=NOTES, photo=PHOTO, default="Pass", presets=None, location=None,
             expect_draft=True):
    global K
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    K = "wolf-creek_full_audit"
    if location:
        at.selectbox(key="location_id").select(location).run()
        K = f"{location}_full_audit"
    for k, v in (presets or {}).items():
        at.session_state[k] = v
    marks, comments = marks or {}, comments or {}
    for i in ALL_IDS:
        at.radio(key=f"mark_{K}_{i}").set_value(marks.get(i, default))
        if i in comments:
            at.text_input(key=f"cmt_{K}_{i}").set_value(comments[i])
    at.text_area(key=f"notes_{K}").set_value(notes)
    at.text_area(key=f"photo_{K}").set_value(photo)
    at.run()
    button(at, "Review input").click().run()
    if not has_draft(at):                       # feedback shown: click again (blocked if a field is vague)
        button(at, "Review input").click().run()
    assert not at.exception and has_draft(at) == expect_draft
    return at


def score_metric(at):
    return next(m.value for m in at.metric if m.label == "Score")


def text(at):
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [i.value for i in at.info]
                    + [x.value for x in at.success] + [x.value for x in at.warning] + [x.value for x in at.error]
                    + [x.value for x in at.subheader])


CL1 = {"CL-1": "Fail"}
CL1_COMMENT = {"CL-1": "Soap dispenser empty at 10:15am"}
ACTION = {"what_to_fix": "Restock soap in the men's restroom by the pro shop.",
          "steps": ["Refill the empty dispenser.", "Add soap to the hourly restroom check."],
          "done_when": "Every restroom dispenser has soap at the next check."}
GOOD_REPLY = {
    "findings": [{"item_id": "CL-1", "severity": "medium", "summary": "The restroom soap dispenser was empty.",
                  "evidence": ["Soap dispenser was empty in the men's restroom"], **ACTION}],
    "consistency_flags": [{"item_id": "OP-2", "quote": "Check-in was quick", "note": "Worth double-checking against the Pass mark."}],
    "field_feedback": [],
}


# ---- structure -------------------------------------------------------------

def test_draft_has_the_standard_report_sections_in_order(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    heads = [m.value for m in at.markdown if m.value.startswith("#### ")]
    assert heads == ["#### 1. Summary", "#### 2. Score", "#### 3. Audit status",
                     "#### 4. Corrective action plan", "#### Worth a second look",
                     "#### 5. What customers are saying (Google reviews)", "#### 6. Consultant observations"]
    t = text(at)
    assert "Wolf Creek Golf Club" in t and "3000 Union Rd SW" in t and "2026-12-sample-1" in t and "Visit:" in t
    assert "Nothing is shared with the franchisee until you generate it" in t
    assert NOTES in [m.value for m in at.markdown] or NOTES in " ".join(x.value for x in at.get("text"))


def test_no_draft_before_review():
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    assert not has_draft(at) and button(at, "Generate compliance assessment") is None


# ---- score, summary and decision -------------------------------------------

def test_without_a_key_the_draft_still_has_score_rules_and_deadlines():
    at = to_draft({"SF-1": "Fail"}, {"SF-1": "Tag dated 03/2024"})
    t = text(at)
    assert score_metric(at) == "93.3%"
    assert "Scoring rules suggest" in t and "Rejected" in t and "A critical item was marked Fail" in t
    assert "AI review unavailable" in t and "no Groq key" in t
    assert "> Tag dated 03/2024" in t and "Due within 24 hours" in t and ":red[critical]" in t
    assert "1 critical item needs action first: Fire extinguishers charged and current." in t


def test_summary_is_factual_and_counts_na(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft({**CL1, "OP-4": "N/A"}, CL1_COMMENT)
    assert "13 of 14 scored items passed (92.9%, minimum 80%). 1 item was marked N/A" in text(at)
    assert "1 other item needs action: Restrooms clean and stocked." in text(at)


def test_all_pass_needs_no_actions(monkeypatch):
    fake_ai(monkeypatch, {})
    at = to_draft()
    assert score_metric(at) == "100.0%" and "No corrective actions are needed" in text(at)
    assert "Approved" in text(at)


def test_all_na_is_not_scorable_and_suggests_nothing(monkeypatch):
    fake_ai(monkeypatch, {})
    at = to_draft(default="N/A")
    assert score_metric(at) == "Not scorable"
    assert "**none** (nothing to score)" in text(at) and "nothing to score for this visit" in text(at)


def test_decision_has_no_preselection_and_gates_generate(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    r = at.radio(key=f"decision_{K}")
    assert r.value is None and list(r.options) == ["Approved", "Conditional / Action Required", "Rejected"]
    assert "Scoring rules suggest: :orange[**Conditional / Action Required**]" in text(at)
    assert button(at, "Generate compliance assessment").disabled
    r.set_value("Conditional / Action Required").run()
    assert not button(at, "Generate compliance assessment").disabled
    assert "differs from the rules" not in text(at)


def test_overriding_the_rules_is_allowed_but_asks_for_a_note(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    at.radio(key=f"decision_{K}").set_value("Approved").run()
    assert "differs from the rules' suggestion (Conditional / Action Required)" in text(at)
    assert not button(at, "Generate compliance assessment").disabled      # a human can override
    at.text_area(key=f"decnote_{K}").set_value("Restocked during the visit.").run()
    assert at.text_area(key=f"decnote_{K}").value == "Restocked during the visit."


def test_decision_survives_a_trip_to_another_location(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    at.radio(key=f"decision_{K}").set_value("Rejected")
    at.text_area(key=f"decnote_{K}").set_value("Re-visit Friday.").run()
    at.selectbox(key="location_id").select("sample-golf").run()
    at.selectbox(key="location_id").select("wolf-creek").run()
    assert at.radio(key=f"decision_{K}").value == "Rejected"
    assert at.text_area(key=f"decnote_{K}").value == "Re-visit Friday."


# ---- action plan -----------------------------------------------------------

def test_action_plan_shows_what_steps_and_by_when(monkeypatch):
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    t = text(at)
    assert len(calls) == 1
    assert "**1. Restrooms clean and stocked** · Cleanliness · :orange[medium] (suggested by AI)" in t
    assert "Due within 48 hours: by" in t and " ET" in t
    assert "> Soap dispenser was empty in the men's restroom" in t
    assert "Restock soap in the men's restroom" in t and "1. Refill the empty dispenser." in t
    assert "Every restroom dispenser has soap" in t
    assert "Check-in was quick" in t and "double-checking" in t
    assert "triage-v4" in t and "openai/gpt-oss-120b" in t


def test_most_urgent_action_comes_first(monkeypatch):
    reply = {"findings": [{"item_id": "CL-1", "severity": "low"}, {"item_id": "SG-1", "severity": "high"}]}
    fake_ai(monkeypatch, reply)
    at = to_draft({"CL-1": "Fail", "SG-1": "Fail", "SF-1": "Fail"},
                  {"CL-1": "Soap out", "SG-1": "Sign cracked", "SF-1": "Tag dated 03/2024"})
    order = [m.value.split("**")[1] for m in at.markdown if m.value.startswith("**") and " · " in m.value and ". " in m.value[:6]]
    assert order == ["1. Fire extinguishers charged and current", "2. Entrance and brand signage intact",
                     "3. Restrooms clean and stocked"]


def test_critical_items_show_a_rule_set_severity_even_if_ai_says_low(monkeypatch):
    fake_ai(monkeypatch, {"findings": [{"item_id": "SF-1", "severity": "low", "summary": "Tag out of date.", "evidence": []}]})
    t = text(to_draft({"SF-1": "Fail"}, {"SF-1": "Tag dated 03/2024"}))
    assert ":red[critical]" in t and "set by rule" in t and ":gray[low]" not in t


def test_fail_with_no_supporting_text_never_reaches_the_draft(monkeypatch):
    fake_ai(monkeypatch, {"findings": [{"item_id": "CL-1", "severity": "low", **ACTION}]})
    at = to_draft(CL1, notes="Arrived 10:00am. Clubhouse floors clean and dry near the entrance. Cart paths clear.",
                  photo="Photo of the cart barn wall with the extinguisher tag dated 03/2024.", expect_draft=False)
    t = text(at)
    assert "Draft compliance assessment" not in t and "Vague input can't be kept as it is" in t


def test_made_up_quotes_never_reach_the_screen(monkeypatch):
    fake_ai(monkeypatch, {"findings": [{"item_id": "CL-1", "severity": "high", "summary": "s",
                                        "evidence": ["The whole restroom was flooded", "Soap dispenser was empty"]}]})
    t = text(to_draft(CL1, CL1_COMMENT))
    assert "flooded" not in t and "1 quote(s) the AI offered were set aside" in t


def test_the_ai_cannot_add_a_fail(monkeypatch):
    fake_ai(monkeypatch, {"findings": [{"item_id": "CL-2", "severity": "high", "summary": "Floors dirty",
                                        "evidence": ["Soap dispenser was empty"]}]})
    at = to_draft(CL1, CL1_COMMENT)
    assert "Floors dirty" not in text(at) and score_metric(at) == "93.3%"


# ---- calls and limits ------------------------------------------------------

def test_one_call_covers_review_and_draft_even_across_reruns(monkeypatch):
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    at.radio(key=f"decision_{K}").set_value("Rejected").run()
    at.run()
    assert len(calls) == 1 and at.session_state["llm_calls"] == 1


def test_changing_the_form_hides_the_draft_and_a_new_review_calls_again(monkeypatch):
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    at.radio(key=f"mark_{K}_CL-2").set_value("N/A").run()
    assert not has_draft(at)
    button(at, "Review input").click().run()
    assert len(calls) == 2 and not has_draft(at)          # the flag is shown in place first
    button(at, "Review input").click().run()
    assert len(calls) == 2 and has_draft(at)


def test_session_cap_stops_ai_calls_but_not_the_draft(monkeypatch):
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT, presets={"llm_calls": SESSION_CALL_CAP})
    assert not calls and f"used the {SESSION_CALL_CAP} AI reviews" in text(at)
    assert score_metric(at) == "93.3%" and button(at, "Try the AI review again") is None


def test_a_paused_service_is_explained_and_can_be_retried(monkeypatch):
    err = GroqError("rate_limited", "The AI service is at its free-tier limit. Please try again in about 30s.", retry_after=30)
    calls = fake_ai(monkeypatch, GOOD_REPLY, error=(err, 1))
    at = to_draft(CL1, CL1_COMMENT)
    assert "free-tier limit" in text(at) and "don't depend on it" in text(at)
    button(at, "Try the AI review again").click().run()
    assert len(calls) == 2
    assert not has_draft(at) and any("Check-in was quick" in i.value for i in at.info)   # fresh result: flag first


def test_a_rejected_key_offers_no_retry_button(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY, error=(GroqError("auth", "The AI service rejected the key."), 5))
    at = to_draft(CL1, CL1_COMMENT)
    assert "rejected the key" in text(at) and button(at, "Try the AI review again") is None


def test_the_sidebar_reports_usage_and_remaining_allowance(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    side = " ".join(c.value for c in at.sidebar.caption)
    assert "openai/gpt-oss-120b" in side and f"1 of {SESSION_CALL_CAP} AI reviews" in side
    assert "999 of 1000 requests left today" in side and "7000 of 8000 tokens left this minute" in side


def test_sidebar_before_any_call_says_the_allowance_is_unknown():
    at = AppTest.from_file(str(APP), default_timeout=30)
    at.run()
    side = " ".join(c.value for c in at.sidebar.caption)
    assert "0 of 12 AI reviews" in side and "not known yet" in side


# ---- Google reviews, side by side ------------------------------------------

REVIEWS = place_json([
    (4, 10, "Great course. The restrooms by the clubhouse could be cleaner though."),
    (2, 20, "Waited 20 minutes to check in. Restrooms were dirty."),
    (5, 30, "Loved it, greens were perfect."),
    (1, 200, "Terrible, cart broke down."),
])
THEMES = {"themes": [
    {"category_id": "cleanliness", "summary": "Customers mentioned restroom cleanliness.",
     "mentions": [{"review": "R1", "quote": "restrooms by the clubhouse could be cleaner"},
                  {"review": "R2", "quote": "Restrooms were dirty"}]},
    {"category_id": "operations", "summary": "A customer mentioned a long wait to check in.",
     "mentions": [{"review": "R2", "quote": "Waited 20 minutes to check in"}]},
    {"category_id": "none", "summary": "A customer mentioned parking.",
     "mentions": [{"review": "R2", "quote": "Restrooms were dirty"}]},
]}


def section(at):
    marks = [m.value for m in at.markdown]
    start = marks.index("#### 5. What customers are saying (Google reviews)")
    end = marks.index("#### 6. Consultant observations")
    return " ".join(marks[start:end]) + " " + " ".join(c.value for c in at.caption)


def test_without_a_places_key_the_section_says_so_and_the_draft_still_works():
    at = to_draft(CL1, CL1_COMMENT)
    assert "Google reviews aren't set up on this deployment" in section(at)
    assert score_metric(at) == "93.3%"


def test_demo_locations_do_not_call_google(monkeypatch):
    calls = fake_places(monkeypatch, REVIEWS)
    at = to_draft(location="sample-golf")
    assert not calls and "shown for real locations only" in section(at)


def test_reviews_sit_beside_findings_with_honest_weighting(monkeypatch):
    g = fake_places(monkeypatch, REVIEWS)
    ai = fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    at = to_draft(CL1, CL1_COMMENT)
    t = section(at)
    assert len(g) == 1 and len(ai) == 2                         # one review call, one themes call
    assert "4.0★ overall from 382 reviews" in t
    assert "Google shared 4 of 382 reviews; 3 from the last 3 months; 1 of those rated 2★ or lower; 1 older." in t
    assert "not the newest" in t and "never change a mark, the score" in t
    assert "IN-PERSON AUDIT (strong evidence)" in t and "CUSTOMERS ON GOOGLE (weak evidence, a small sample)" in t
    assert "Fail: Restrooms clean and stocked" in t and ":orange[Recurring: 2 reviews]" in t
    assert "Possible link" in t and "not a cause or proof" in t
    assert ":gray[1 review, not a pattern]" in t and "Worth a look on the next visit" in t   # operations: no Fail
    assert "4★ review, mostly positive" in t and "2★ low-rating review" in t
    assert "Other customer comments" in t
    assert "Terrible, cart broke down" not in " ".join(m.value for m in at.markdown)   # older than 3 months: no theme
    assert "themes-v1" in t


def test_reviews_never_change_the_score_or_suggested_status(monkeypatch):
    fake_places(monkeypatch, REVIEWS)
    fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    at = to_draft(CL1, CL1_COMMENT)
    assert score_metric(at) == "93.3%" and "Scoring rules suggest: :orange[**Conditional / Action Required**]" in text(at)


def test_no_recent_reviews_means_no_theme_call(monkeypatch):
    fake_places(monkeypatch, place_json([(1, 120, "Old complaint."), (5, 300, "Old praise.")]))
    ai = fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    at = to_draft(CL1, CL1_COMMENT)
    assert len(ai) == 1 and "None of the reviews Google shared are from the last 3 months" in section(at)


def test_a_place_with_no_reviews_at_all(monkeypatch):
    fake_places(monkeypatch, place_json([], rating=None, count=0))
    ai = fake_ai(monkeypatch, GOOD_REPLY)
    at = to_draft(CL1, CL1_COMMENT)
    assert len(ai) == 1 and "Google shared 0 reviews" in section(at)


def test_only_praise_shows_no_complaints(monkeypatch):
    fake_places(monkeypatch, place_json([(5, 3, "Perfect."), (4, 9, "Very good.")]))
    fake_ai(monkeypatch, GOOD_REPLY, {"themes": []})
    assert "No complaints or critical remarks in the recent reviews" in section(to_draft(CL1, CL1_COMMENT))


def test_google_errors_are_explained_and_nothing_breaks(monkeypatch):
    fake_places(monkeypatch, error=PlacesError("quota", "Google's daily limit for this key has been reached."))
    at = to_draft(CL1, CL1_COMMENT)
    assert "daily limit" in section(at) and score_metric(at) == "93.3%"


def test_theme_ai_failure_still_lists_the_reviews(monkeypatch):
    fake_places(monkeypatch, REVIEWS)
    fake_ai(monkeypatch, GOOD_REPLY)
    import engine.review_themes as rt

    def offline(*_a, **_k):
        raise GroqError("network", "Couldn't reach the AI service.")
    monkeypatch.setattr(rt, "run_themes", offline)
    at = to_draft(CL1, CL1_COMMENT)
    t = section(at)
    assert "Review themes unavailable: Couldn't reach the AI service." in t
    assert any(e.label == "The 4 reviews Google shared" for e in at.expander)


def test_every_visitor_shares_one_google_call_and_one_theme_call(monkeypatch):
    g = fake_places(monkeypatch, REVIEWS)
    ai = fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    to_draft(CL1, CL1_COMMENT)
    second = to_draft(CL1, CL1_COMMENT)                     # a new session, same day
    assert len(g) == 1 and len(ai) == 3                     # 2 reviews of input, 1 themes call in all
    assert "Google calls this session: 0" in " ".join(c.value for c in second.sidebar.caption)
    assert "Recurring: 2 reviews" in section(second)


def test_sidebar_counts_google_calls(monkeypatch):
    fake_places(monkeypatch, REVIEWS)
    fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    at = to_draft(CL1, CL1_COMMENT)
    side = " ".join(c.value for c in at.sidebar.caption)
    assert "Google calls this session: 1" in side


# ---- issuing the assessment ---------------------------------------------------

def issue(at, decision="Conditional / Action Required", note=""):
    at.radio(key=f"decision_{K}").set_value(decision)
    if note:
        at.text_area(key=f"decnote_{K}").set_value(note)
    at.run()
    button(at, "Generate compliance assessment").click().run()
    assert not at.exception
    return at


def downloads(at):
    return [d.label for d in at.get("download_button")]


def test_generate_replaces_the_draft_with_the_issued_assessment(monkeypatch):
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    at = issue(to_draft(CL1, CL1_COMMENT), note="Restocked during the visit.")
    heads = [x.value for x in at.subheader]
    assert "Compliance assessment" in heads and DRAFT not in heads
    assert heads[heads.index("Compliance assessment") + 1:] == ["1. Summary", "2. Severity/risk classification per audit category",
                         "3. Consultant observations", "4. Corrective action plan", "5. How this report was made"]
    t = text(at)
    assert "Audit status: Conditional / Action Required" in t and "Score: 93.3% (minimum 80%)" in t
    assert "Restocked during the visit." in t and "Within 48 hours" in t and "version 1" in t
    assert "Restrooms clean and stocked: due by" in t                    # the summary's action line
    assert "Soap dispenser empty at 10:15am" in t                         # consultant notes per category
    assert downloads(at) == ["Download PDF", "Download audit record (JSON)"]
    assert len(calls) == 1                        # issuing makes no AI call


def test_issued_report_leaves_out_internal_details(monkeypatch):
    """The franchisee sees no AI trail, hashes, rule versions, flags or pass/fail counts in the status."""
    fake_ai(monkeypatch, GOOD_REPLY)
    at = issue(to_draft(CL1, CL1_COMMENT))
    t = text(at.main)   # the main page (the sidebar is the consultant's); the locked form never shows these
    for hidden in ("SHA-256", "openai", "triage-v", "AI review", "Pass 14", "Worth a second look",
                   "Decided by", "Done when", "Standard: Restrooms", "Quotes set aside"):
        assert hidden not in t, hidden
    assert "Standard: Golf Club · Full Audit · Sample Golf Club Brand]" in t     # no version code


def test_issued_form_is_locked(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = issue(to_draft(CL1, CL1_COMMENT))
    assert at.radio(key=f"mark_{K}_CL-1").disabled and at.text_area(key=f"notes_{K}").disabled
    assert button(at, "Review input").disabled
    assert "form is locked" in text(at)


def test_reopen_brings_the_draft_back_and_reissue_makes_version_2(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = issue(to_draft(CL1, CL1_COMMENT))
    first = at.session_state["issued"][K]["record"]["record_id"]
    button(at, "Reopen to edit").click().run()
    assert any(s.value == DRAFT for s in at.subheader) and not at.radio(key=f"mark_{K}_CL-1").disabled
    assert at.radio(key=f"decision_{K}").value == "Conditional / Action Required"   # kept
    issue(at, decision="Rejected")
    rec = at.session_state["issued"][K]["record"]
    assert rec["version"] == 2 and rec["supersedes"] == first and rec["result"]["decision"] == "Rejected"
    assert f"replaces {first}" in text(at)


def test_issued_report_includes_google_reviews(monkeypatch):
    fake_places(monkeypatch, REVIEWS)
    fake_ai(monkeypatch, GOOD_REPLY, THEMES)
    at = issue(to_draft(CL1, CL1_COMMENT))
    t = text(at)
    assert "What customers are saying" in t and "(2 reviews)" in t
    assert "written by customers, not by your field consultant" in t and "at most 5 reviews" in t
    assert "What customers are saying (Google reviews)" not in t          # no separate Google section


def test_all_pass_can_be_issued_as_approved(monkeypatch):
    fake_ai(monkeypatch, {})
    at = issue(to_draft(), decision="Approved")
    t = text(at)
    assert "Audit status: Approved" in t and "No corrective actions are needed." in t
    assert "No items were marked Fail" in t and "**Action**" not in t


def test_example_button_is_disabled_while_an_assessment_is_issued(monkeypatch):
    fake_ai(monkeypatch, GOOD_REPLY)
    at = issue(to_draft(CL1, CL1_COMMENT))
    assert button(at, "Load example visit").disabled


# ---- app-wide daily cap (protects the free tier on a public link) --------------

def test_app_wide_cap_stops_ai_calls_for_every_visitor(monkeypatch):
    import assessment_view
    monkeypatch.setattr(assessment_view, "APP_DAILY_CAP", 1)
    calls = fake_ai(monkeypatch, GOOD_REPLY, GOOD_REPLY)
    first = to_draft(CL1, CL1_COMMENT)                 # visitor 1 uses the only call
    assert len(calls) == 1 and "Whole demo today: 1 of 1 AI calls" in text(first.sidebar)
    second = to_draft(CL1, CL1_COMMENT)                # visitor 2, a fresh session
    assert len(calls) == 1 and "used its 1 AI calls for today" in text(second)
    assert score_metric(second) == "93.3%" and button(second, "Try the AI review again") is None


def test_a_call_that_never_reached_groq_gives_the_reservation_back(monkeypatch):
    import assessment_view
    fake_ai(monkeypatch, GOOD_REPLY, error=(GroqError("no_key", "No AI key is set up."), 5))
    to_draft(CL1, CL1_COMMENT)
    assert assessment_view.app_calls_today() == 0


def test_app_wide_count_starts_again_on_a_new_day(monkeypatch):
    import assessment_view
    u = assessment_view._app_usage()
    u["day"], u["calls"] = "2000-01-01", assessment_view.APP_DAILY_CAP
    calls = fake_ai(monkeypatch, GOOD_REPLY)
    to_draft(CL1, CL1_COMMENT)
    assert len(calls) == 1 and assessment_view.app_calls_today() == 1


def test_consultant_changes_severity_in_the_draft_and_the_record_shows_it(monkeypatch):
    fake_ai(monkeypatch, {"findings": [{"item_id": "CL-1", "severity": "medium", **ACTION}]})
    at = to_draft(CL1, CL1_COMMENT)
    box = at.selectbox(key=f"sev_{K}_CL-1")
    assert box.value == "medium" and "AI suggested: medium." in text(at)
    box.select("high").run()
    t = text(at)
    assert "set by you" in t and "Due within 24 hours" in t
    t = text(issue(at).main)
    assert "Within 24 hours" in t and "High" in t                          # the issued report follows
    action = at.session_state["issued"][K]["record"]["actions"][0]
    assert (action["severity"], action["severity_set_by"], action["ai_suggested_severity"],
            action["deadline_hours"]) == ("high", "consultant", "medium", 24)   # the audit trail keeps both


def test_critical_item_has_no_severity_dropdown(monkeypatch):
    crit = next(i for i in GOLF.items if i.critical)
    fake_ai(monkeypatch, {"findings": [{"item_id": crit.id, "severity": "low", **ACTION}]})
    at = to_draft({crit.id: "Fail"}, {crit.id: "Extinguisher tag expired March 2026, pro shop wall"})
    assert not any(b.key == f"sev_{K}_{crit.id}" for b in at.selectbox)
    assert "set by the standard's rule for this item" in text(at)
