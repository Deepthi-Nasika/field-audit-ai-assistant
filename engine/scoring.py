"""Scoring and the suggested audit status. Plain code, no AI, same answer every time."""
from __future__ import annotations

from dataclasses import dataclass

from engine.models import FAIL, NA, PASS, AuditInput
from engine.standards import Item, Standards

APPROVED = "Approved"
CONDITIONAL = "Conditional / Action Required"
REJECTED = "Rejected"


@dataclass(frozen=True)
class CategoryScore:
    category_id: str
    name: str
    passed: int
    failed: int
    na: int

    @property
    def pct(self) -> float | None:
        denom = self.passed + self.failed
        return None if denom == 0 else self.passed * 100 / denom


@dataclass(frozen=True)
class ScoreResult:
    passed: int
    failed: int
    na: int
    unmarked: int
    categories: tuple[CategoryScore, ...]
    failed_items: tuple[Item, ...]
    critical_failed: tuple[Item, ...]
    min_pass_pct: float
    suggested_status: str | None  # None when there is nothing to score
    reasons: tuple[str, ...]

    @property
    def pct(self) -> float | None:
        denom = self.passed + self.failed
        return None if denom == 0 else self.passed * 100 / denom


def _fmt(pct: float) -> str:
    return f"{pct:.1f}%"


def score(audit: AuditInput, standards: Standards) -> ScoreResult:
    """Score = Pass / (Pass + Fail). N/A is left out of the denominator."""
    cats: list[CategoryScore] = []
    failed_items: list[Item] = []
    passed = failed = na = unmarked = 0

    for cat in standards.categories:
        p = f = n = 0
        for item in cat.items:
            mark = audit.checklist.get(item.id)
            response = mark.response if mark else None
            if response == PASS:
                p += 1
            elif response == FAIL:
                f += 1
                failed_items.append(item)
            elif response == NA:
                n += 1
            else:
                unmarked += 1
        cats.append(CategoryScore(cat.id, cat.name, p, f, n))
        passed, failed, na = passed + p, failed + f, na + n

    critical = tuple(i for i in failed_items if i.critical)
    denom = passed + failed
    reasons: list[str] = []

    if denom == 0:
        status = None
        reasons.append("Every item is N/A or unmarked, so there is nothing to score. "
                       "No status is suggested; the decision is yours.")
    else:
        # Exact integer comparison: no float rounding at the pass mark.
        meets_mark = passed * 100 >= standards.min_pass_pct * denom
        pct = passed * 100 / denom
        if critical:
            status = REJECTED
            names = ", ".join(i.title for i in critical)
            reasons.append(f"A critical item was marked Fail: {names}.")
        elif not meets_mark:
            status = REJECTED
            reasons.append(
                f"The score of {_fmt(pct)} is below the {standards.min_pass_pct:g}% minimum."
            )
        elif failed:
            status = CONDITIONAL
            reasons.append(
                f"The score of {_fmt(pct)} meets the {standards.min_pass_pct:g}% minimum, "
                f"but {failed} non-critical {'item was' if failed == 1 else 'items were'} marked Fail and need action."
            )
        else:
            status = APPROVED
            reasons.append(
                f"The score of {_fmt(pct)} meets the {standards.min_pass_pct:g}% minimum "
                "and no items were marked Fail."
            )
        if critical and meets_mark:
            reasons.append(f"The score of {_fmt(pct)} would otherwise meet the minimum.")

    return ScoreResult(
        passed=passed,
        failed=failed,
        na=na,
        unmarked=unmarked,
        categories=tuple(cats),
        failed_items=tuple(failed_items),
        critical_failed=critical,
        min_pass_pct=standards.min_pass_pct,
        suggested_status=status,
        reasons=tuple(reasons),
    )
