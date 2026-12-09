"""Example visits for the demo's "Load example visit" button."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from engine.models import MARKS, PASS
from engine.standards import Standards

EXAMPLES_PATH = Path(__file__).resolve().parent.parent / "data" / "example_visits.yaml"


@dataclass(frozen=True)
class Example:
    marks: dict[str, str]            # every item of the standard, unlisted ones Pass
    comments: dict[str, str] = field(default_factory=dict)
    notes: str = ""
    photo: str = ""


def load_example(standards: Standards, path: Path | str = EXAMPLES_PATH) -> Example | None:
    """The example for this standard, or None if there isn't one. Unknown item ids or marks raise."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw = data.get(f"{standards.type_id}/{standards.standard_id}")
    if not raw:
        return None
    ids = {i.id for i in standards.items}
    marks, comments = raw.get("marks") or {}, raw.get("comments") or {}
    unknown = (set(marks) | set(comments)) - ids
    if unknown:
        raise ValueError(f"Example visit names items not in {standards.standard_id}: {sorted(unknown)}")
    bad = {m for m in marks.values() if m not in MARKS}
    if bad:
        raise ValueError(f"Example visit uses unknown marks: {sorted(bad)}")
    return Example({i: marks.get(i, PASS) for i in sorted(ids)},
                   {k: str(v) for k, v in comments.items()}, str(raw.get("notes") or ""), str(raw.get("photo") or ""))
