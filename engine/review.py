"""What happens when the consultant clicks Review input.

1. Free checks first: every item marked, notes and photo description written.
   If anything is missing, no AI call is made.
2. Otherwise one AI call reviews the input (only when the input changed since the last call).
3. If the AI (or a rule) says a field needs more detail, that feedback is shown next to the
   field. The consultant must edit every field that got feedback: clicking Review again with
   a flagged field unchanged does not continue (vague input can't be kept as it is). Later
   reviews only ask about fields edited since the last round: a field that already passed
   and wasn't changed stays accepted.
4. A consistency flag on a Pass or N/A item is only a prompt to double-check: clicking again
   unchanged keeps the mark. After MAX_FEEDBACK_ROUNDS rounds of feedback, once every flagged
   field has been edited, the review passes and the consultant's edited wording stands.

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
    made_for: AuditInput | None = None   # the input this outcome reviewed
    since: AuditInput | None = None      # the input the previous feedback round reviewed, if any

    def result(self, audit: AuditInput, standards: Standards) -> TriageResult:
        """The AI's checked result, or the rule-only result when the AI wasn't available.

        After a feedback round, only fields edited since that round can get new questions or
        flags: a field that was already reviewed and left unchanged stays accepted, so the
        consultant isn't asked about something that passed a minute ago."""
        r = self.run.result if self.run else validate_triage({}, audit, standards)
        if self.since is None or self.made_for is None:
            return r
        now, before = self.made_for, self.since
        edited = [(f, i) for f, i in _fields(now) if not _unchanged(f, i, now, before)]
        edited_text = " ".join(_text(now, f, i) for f, i in edited)
        return dataclasses.replace(
            r,
            feedback=[f for f in r.feedback if (f.field, f.item_id if f.field == "item" else None) in edited],
            flags=[fl for fl in r.flags                       # its item's mark changed, or its quote is new
                   if ("item", fl.item_id) in edited or quote_in_text(fl.quote, edited_text)],
        )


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
    shown_feedback: tuple = ()     # the field feedback shown in the last round
    blocked: bool = False          # last click had flagged fields still unedited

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
    if state.passed_fp != fp and unresolved_feedback(state, audit):
        state.blocked = True       # a flagged field was left as it is: vague input can't be kept
        state.passed_fp = None
        return FEEDBACK, []
    state.blocked = False
    if state.outcome_fp != fp:
        state.outcome = fetch(audit, standards)
        state.outcome.made_for, state.outcome.since = audit, state.reviewed
        state.outcome_fp = fp

    result = state.outcome.result(audit, standards)
    if result.needs_attention and state.rounds < MAX_FEEDBACK_ROUNDS and state.shown_fp != fp:
        state.rounds += 1
        state.shown_fp = fp
        state.reviewed = audit
        state.shown_feedback = tuple(result.feedback)
        state.passed_fp = None
        return FEEDBACK, []

    if state.passed_fp != fp or state.passed_at is None:
        state.passed_at = now()
    state.passed_fp = fp
    return PASSED, []


def _fields(audit: AuditInput) -> list[tuple[str, str | None]]:
    return [("notes", None), ("photo", None)] + [("item", iid) for iid in audit.checklist]


def _text(audit: AuditInput, field: str, item_id: str | None) -> str:
    if field == "notes":
        return audit.notes
    if field == "photo":
        return audit.photo_description
    entry = audit.checklist.get(item_id)
    return entry.comment if entry else ""


def _unchanged(field: str, item_id: str | None, audit: AuditInput, before: AuditInput) -> bool:
    if field == "notes":
        return audit.notes == before.notes
    if field == "photo":
        return audit.photo_description == before.photo_description
    return audit.checklist.get(item_id) == before.checklist.get(item_id)


def unresolved_feedback(state: ReviewState, audit: AuditInput) -> list:
    """Feedback from the last round whose field the consultant hasn't edited yet."""
    if state.reviewed is None:
        return []
    return [f for f in state.shown_feedback if _unchanged(f.field, f.item_id, audit, state.reviewed)]


def visible_feedback(state: ReviewState, result: TriageResult, audit: AuditInput) -> TriageResult:
    """Only the notes whose field is unchanged since the review. Editing a field clears its note."""
    before = state.reviewed
    if before is None:
        return result
    return dataclasses.replace(
        result,
        feedback=[f for f in result.feedback if _unchanged(f.field, f.item_id, audit, before)],
        flags=[fl for fl in result.flags
               if _unchanged("item", fl.item_id, audit, before) and quote_in_text(fl.quote, audit.evidence_text())],
    )


def retry(state: ReviewState) -> None:
    """Forget the stored AI outcome so the next review calls the AI again."""
    state.outcome = None
    state.outcome_fp = None
    state.shown_fp = None   # a fresh AI result gets its own look
    state.passed_fp = None
    state.shown_feedback = ()   # the AI's earlier notes no longer bind
    state.blocked = False
