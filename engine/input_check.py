"""Free checks that run before any AI call: is everything filled in?

No AI, no word counts and no wording rules. Whether the text is specific enough is
judged by the AI review, which then suggests what to add next to the field itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from engine.models import AuditInput
from engine.standards import Standards

NOTES = "notes"
PHOTO = "photo"
ITEM = "item"

NOTES_LABEL = "Notes from the visit"
PHOTO_LABEL = "Photo description"

PLACEHOLDERS = {
    "n/a", "na", "none", "nothing", "no notes", "no comment", "test", "ok", "okay",
    "fine", "good", "bad", "tbd", "todo", "-", ".", "...", "asdf", "xxx",
}


@dataclass(frozen=True)
class Gap:
    field: str                # 'notes' | 'photo' | 'item'
    message: str
    item_id: str | None = None


def text_problem(text: str | None, label: str) -> str | None:
    """Why this required text can't be reviewed yet, or None if it can."""
    clean = (text or "").strip()
    if not clean:
        return f"{label} is required."
    lowered = clean.lower().strip(" .!")
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", clean)}
    if lowered in PLACEHOLDERS or len(words) < 2:
        return f"{label} reads like a placeholder. Describe what you observed."
    return None


def precheck(audit: AuditInput, standards: Standards) -> list[Gap]:
    """Everything that must be filled in before the AI review runs."""
    gaps = [Gap(ITEM, "Needs a mark.", iid) for iid in audit.unmarked_items([i.id for i in standards.items])]
    for field, label, text in ((NOTES, NOTES_LABEL, audit.notes), (PHOTO, PHOTO_LABEL, audit.photo_description)):
        problem = text_problem(text, label)
        if problem:
            gaps.append(Gap(field, problem))
    return gaps


def summarize(gaps: list[Gap], total_items: int) -> str:
    """One line for the button tooltip and the note beside it."""
    parts = []
    unmarked = sum(g.field == ITEM for g in gaps)
    if unmarked:
        parts.append(f"{unmarked} of {total_items} checklist items still need a mark")
    parts += [g.message.rstrip(".") for g in gaps if g.field != ITEM]
    return "; ".join(parts) + "." if parts else ""
