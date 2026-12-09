"""The compliance assessment as data: one object the draft, the issued report and the
downloads are all built from. Plain code: the summary and due dates come from rules,
never from the AI, so they can't overstate anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from engine.guardrails import CRITICAL, Finding, Flag, TriageResult
from engine.models import AuditInput
from engine.registry import Location
from engine.review_themes import CustomerFeedback
from engine.scoring import APPROVED, CONDITIONAL, REJECTED, ScoreResult
from engine.standards import Standards

DECISIONS = (APPROVED, CONDITIONAL, REJECTED)
SEVERITY_ORDER = {CRITICAL: 0, "high": 1, "medium": 2, "low": 3, None: 4}


@dataclass(frozen=True)
class ActionItem:
    finding: Finding
    category: str
    due_at: datetime | None        # visit time + the standard's deadline for this severity


@dataclass(frozen=True)
class AiTrail:
    model: str | None
    prompt_version: str | None
    reviewed_at: str | None
    error: str | None              # why the AI wasn't used, if it wasn't
    dropped_quotes: int
    tone_replaced: int


@dataclass(frozen=True)
class Report:
    location: Location
    standards: Standards
    visit_at: datetime
    score: ScoreResult
    decision: str | None           # the consultant's call; None until chosen
    decision_note: str
    summary: str
    actions: tuple[ActionItem, ...]
    flags: tuple[Flag, ...]
    notes: str
    photo_description: str
    ai: AiTrail
    customers: CustomerFeedback | None = None   # Google reviews: context only, never scored

    @property
    def gaps(self) -> int:
        return sum(a.finding.needs_detail for a in self.actions)

    @property
    def differs_from_rules(self) -> bool:
        return bool(self.decision and self.score.suggested_status and self.decision != self.score.suggested_status)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def build_summary(sc: ScoreResult, actions: tuple[ActionItem, ...]) -> str:
    """A short, factual summary built from the counts. No adjectives, no judgement."""
    if sc.pct is None:
        return "Every item was marked N/A, so there is nothing to score for this visit."
    scored = sc.passed + sc.failed
    parts = [f"{sc.passed} of {scored} scored items passed ({sc.pct:.1f}%, minimum {sc.min_pass_pct:g}%)."]
    if sc.na:
        parts.append(f"{_plural(sc.na, 'item was', 'items were')} marked N/A and left out of the score.")
    if not actions:
        parts.append("No corrective actions are needed.")
        return " ".join(parts)
    crit = [a for a in actions if a.finding.severity == CRITICAL]
    if crit:
        parts.append(f"{_plural(len(crit), 'critical item')} need{'s' if len(crit) == 1 else ''} action first: "
                     + ", ".join(a.finding.item_title for a in crit) + ".")
    others = [a for a in actions if a.finding.severity != CRITICAL]
    if others:
        parts.append(f"{_plural(len(others), 'other item')} need{'s' if len(others) == 1 else ''} action: "
                     + ", ".join(a.finding.item_title for a in others) + ".")
    gaps = sum(a.finding.needs_detail for a in actions)
    if gaps:
        parts.append(f"{_plural(gaps, 'finding has', 'findings have')} no detail recorded and "
                     f"need{'s' if gaps == 1 else ''} follow-up from the consultant.")
    return " ".join(parts)


def build_report(audit: AuditInput, location: Location, standards: Standards, sc: ScoreResult,
                 result: TriageResult, visit_at: datetime, decision: str | None = None,
                 decision_note: str = "", run=None, error=None,
                 customers: CustomerFeedback | None = None) -> Report:
    position = {i.id: n for n, i in enumerate(standards.items)}
    actions = tuple(sorted(
        (ActionItem(f, standards.category(f.category_id).name,
                    visit_at + timedelta(hours=f.deadline_hours) if f.deadline_hours else None)
         for f in result.findings),
        key=lambda a: (SEVERITY_ORDER[a.finding.severity], position[a.finding.item_id]),
    ))
    trail = AiTrail(
        model=run.model if run else None,
        prompt_version=run.prompt_version if run else None,
        reviewed_at=run.at if run else None,
        error=None if run else (error.message if error else "AI review not run."),
        dropped_quotes=result.dropped_quotes,
        tone_replaced=result.tone_replaced,
    )
    return Report(location, standards, visit_at, sc, decision if decision in DECISIONS else None,
                  (decision_note or "").strip(), build_summary(sc, actions), actions,
                  tuple(result.flags), audit.notes.strip(), audit.photo_description.strip(), trail,
                  customers)
