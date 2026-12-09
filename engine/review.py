"""What happens when the consultant clicks Review input.

1. Free checks first: every item marked, notes and photo description written.
   If anything is missing, no AI call is made.
2. Otherwise one AI call reviews the input (only when the input changed since the last call).
3. If the AI (or a rule) says a field needs more detail, that feedback is shown next to the
   field, and the consultant can edit and click Review again.
4. Clicking Review again with nothing changed means "this is all I observed": the review
   passes, and any gap is carried into the draft as "Detail not recorded, needs follow-up".
   After MAX_FEEDBACK_ROUNDS rounds of feedback the review passes on the next click either way.

The AI never fills a gap by guessing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

import dataclasses

from engine.guardrails import TriageResult, quote_in_text, validate_triage
from engine.input_check import Gap, precheck
from engine.llm import GroqError
from engine.models import AuditInput
from engine.standards import Standards
from engine.triage import TriageRun

MAX_FEEDBACK_ROUNDS = 2
VISIT_TZ = ZoneInfo("America/New_York")   # every POC location is in Atlanta (or a demo entry)

GAPS = "gaps"           # free checks failed, no AI call made
FEEDBACK = "feedback"   # feedback shown in place, consultant may edit
PASSED = "passed"       # ready for the draft


@dataclass
class Outcome:
    run: TriageRun | None = None
    error: GroqError | None = None

    def result(self, audit: AuditInput, standards: Standards) -> TriageResult:
        """The AI's checked result, or the rule-only result when the AI wasn't available."""
        return self.run.result if self.run else validate_triage({}, audit, standards)


@dataclass
class ReviewState:
    clicked: bool = False          # Review pressed at least once, so free-check gaps are shown
    outcome: Outcome | None = None
    outcome_fp: str | None = None  # the input the stored outcome was made for
    shown_fp: str | None = None    # the input the feedback was last shown for
    reviewed: AuditInput | None = None  # that input itself, so each note can tell if its field was edited
    rounds: int = 0                # feedback rounds shown so far
    passed_fp: str | None = None   # the input that passed review
    passed_at: datetime | None = None  # when it passed: the visit time deadlines count from

    def status(self, fp: str) -> str | None:
        if self.passed_fp == fp:
            return PASSED
        if self.shown_fp and self.passed_fp is None and self.outcome:
            return FEEDBACK
        return None


Fetch = Callable[[AuditInput, Standards], Outcome]


def review(state: ReviewState, audit: AuditInput, standards: Standards, fetch: Fetch,
           now: Callable[[], datetime] = lambda: datetime.now(VISIT_TZ)) -> tuple[str, list[Gap]]:
    """Run one click of Review input. Updates `state` and returns (status, free-check gaps)."""
    state.clicked = True
    gaps = precheck(audit, standards)
    if gaps:
        state.passed_fp = None
        return GAPS, gaps

    fp = audit.fingerprint()
    if state.outcome_fp != fp:
        state.outcome = fetch(audit, standards)
        state.outcome_fp = fp

    result = state.outcome.result(audit, standards)
    if result.needs_attention and state.rounds < MAX_FEEDBACK_ROUNDS and state.shown_fp != fp:
        state.rounds += 1
        state.shown_fp = fp
        state.reviewed = audit
        state.passed_fp = None
        return FEEDBACK, []

    if state.passed_fp != fp or state.passed_at is None:
        state.passed_at = now()
    state.passed_fp = fp
    return PASSED, []


def visible_feedback(state: ReviewState, result: TriageResult, audit: AuditInput) -> TriageResult:
    """Only the notes whose field is unchanged since the review. Editing a field clears its note."""
    before = state.reviewed
    if before is None:
        return result

    def unchanged(field: str, item_id: str | None) -> bool:
        if field == "notes":
            return audit.notes == before.notes
        if field == "photo":
            return audit.photo_description == before.photo_description
        return audit.checklist.get(item_id) == before.checklist.get(item_id)

    return dataclasses.replace(
        result,
        feedback=[f for f in result.feedback if unchanged(f.field, f.item_id)],
        flags=[fl for fl in result.flags
               if unchanged("item", fl.item_id) and quote_in_text(fl.quote, audit.evidence_text())],
    )


def retry(state: ReviewState) -> None:
    """Forget the stored AI outcome so the next review calls the AI again."""
    state.outcome = None
    state.outcome_fp = None
    state.shown_fp = None   # a fresh AI result gets its own look
    state.passed_fp = None
