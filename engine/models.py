"""Audit input model: what the consultant gives the system."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

# The consultant's mark on each checklist item.
#   Pass = meets all standards for the item
#   Fail = violates the standard
#   N/A  = does not apply to this location (left out of the score)
PASS = "Pass"
FAIL = "Fail"
NA = "N/A"
MARKS = (PASS, FAIL, NA)


@dataclass
class ChecklistEntry:
    response: str | None = None  # None until the consultant marks it
    comment: str = ""

    def is_blank(self) -> bool:
        return self.response is None and not self.comment.strip()


@dataclass
class AuditInput:
    checklist: dict[str, ChecklistEntry] = field(default_factory=dict)
    notes: str = ""
    photo_description: str = ""

    def answered_items(self) -> dict[str, ChecklistEntry]:
        return {k: v for k, v in self.checklist.items() if not v.is_blank()}

    def unmarked_items(self, item_ids) -> list[str]:
        """Item ids that still have no Pass / Fail / N/A mark."""
        return [i for i in item_ids if self.checklist.get(i, ChecklistEntry()).response is None]

    def tally(self) -> dict[str, int]:
        counts = {m: 0 for m in MARKS}
        for e in self.checklist.values():
            if e.response in counts:
                counts[e.response] += 1
        return counts

    def is_empty(self) -> bool:
        return (
            not self.answered_items()
            and not self.notes.strip()
            and not self.photo_description.strip()
        )

    def evidence_text(self) -> str:
        """All consultant-written text, in one string. Used later to verify quotes."""
        parts = [self.notes.strip(), self.photo_description.strip()]
        parts += [e.comment.strip() for e in self.checklist.values()]
        return "\n".join(p for p in parts if p)

    def fingerprint(self) -> str:
        """Stable hash of everything entered. Changes if the consultant edits anything."""
        payload = json.dumps(asdict(self), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
