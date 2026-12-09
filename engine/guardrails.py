"""Checks applied to whatever the AI returns, before anything reaches the screen.

The rule that matters most: the consultant's marks are final. The AI can describe a Fail,
draft its corrective action, point out a possible mismatch, or say which field needs more
detail. It cannot create, remove or change a Fail, it cannot show a quote the consultant
didn't write, and it never sets a severity for a critical item or any deadline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from engine.models import FAIL, NA, PASS, AuditInput
from engine.standards import Standards

SEVERITIES = ("low", "medium", "high")
CRITICAL = "critical"
MAX_FEEDBACK = 6           # AI feedback entries; system entries come on top
MAX_FLAGS = 5
MAX_QUOTES = 3
MIN_STEPS, MAX_STEPS = 2, 4
SUMMARY_LIMIT = 300
NOTE_LIMIT = 220
ACTION_LIMIT = 220
STEP_LIMIT = 160
FIELDS = ("notes", "photo", "item")
SUGGESTION_MIN, SUGGESTION_LIMIT = 15, 200   # one plain sentence per box
SYSTEM_SUGGESTION = ("Describe what you saw, where it was (for example, gate 3 or kitchen 2) "
                     "and how much or how many.")
# A short Fail comment that hedges ("a little", "kind of") is too thin to act on, whatever
# the AI said. This rule makes sure it is always asked about, even if the AI misses it.
HEDGE = re.compile(r"\b(a little|a bit|kind of|sort of|kinda|somewhat|slightly|maybe|possibly|"
                   r"might have|not great|not ideal)\b", re.IGNORECASE)
HEDGE_MAX_WORDS = 8
HEDGE_SUGGESTION = ("Say where it was and what exactly you saw (for example, the clubhouse lobby, "
                    "a mud trail about 2 metres long).")

# Words that don't belong in a partner-facing report. Text containing them is replaced
# with neutral wording from the standard instead of being shown.
HARSH = re.compile(
    r"\b(violat\w*|negligen\w*|unacceptabl\w*|careless\w*|lazy|lazi\w*|incompeten\w*|"
    r"penalt\w*|breach\w*|terminat\w*|lawsuit\w*|liabl\w*|liabilit\w*|blame\w*|fault\w*|"
    r"disgust\w*|shameful|sloppy)\b",
    re.IGNORECASE)


class TriageParseError(ValueError):
    """The AI's reply didn't have the shape we asked for."""


@dataclass(frozen=True)
class Finding:
    item_id: str
    item_title: str
    category_id: str
    severity: str | None        # 'low' | 'medium' | 'high' | 'critical' | None (unrated)
    severity_source: str        # 'ai' | 'rule' (critical item) | 'consultant' | 'none'
    summary: str
    evidence: tuple[str, ...]   # verbatim quotes from the consultant's own text
    needs_detail: bool          # no supporting text: shown as "Detail not recorded, needs follow-up"
    what_to_fix: str = ""
    steps: tuple[str, ...] = ()
    done_when: str = ""
    action_source: str = "standard"   # 'ai' | 'standard' (neutral fallback built from the standard)
    deadline_hours: int | None = None  # from the standard's rules by severity; None if unrated
    suggested_severity: str | None = None  # the AI's suggestion, kept when the consultant changes it


@dataclass(frozen=True)
class Flag:
    item_id: str
    item_title: str
    mark: str
    quote: str
    note: str


@dataclass(frozen=True)
class Feedback:
    """One sentence shown under one input field: the unclear words, and exactly what to add."""
    field: str                  # 'notes' | 'photo' | 'item'
    suggestion: str             # e.g. "Specify the location (for example, gate 3) and the affected area."
    quote: str = ""             # the consultant's unclear words, verbatim from THIS field
    item_id: str | None = None
    origin: str = "ai"          # 'ai' | 'system'


@dataclass
class TriageResult:
    findings: list[Finding] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    feedback: list[Feedback] = field(default_factory=list)
    dropped_quotes: int = 0     # quotes the AI gave that weren't in the consultant's text
    tone_replaced: int = 0      # AI texts replaced because their wording was harsh

    def feedback_for(self, field_name: str, item_id: str | None = None) -> Feedback | None:
        return next((f for f in self.feedback if f.field == field_name and f.item_id == item_id), None)

    def flag_for(self, item_id: str) -> Flag | None:
        return next((f for f in self.flags if f.item_id == item_id), None)

    @property
    def needs_attention(self) -> bool:
        return bool(self.feedback or self.flags)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    """True if `quote` appears in `text`, ignoring case and runs of whitespace."""
    q = _squash(quote).strip(" \"'“”‘’.,;:")
    return len(q) >= 3 and q in _squash(text)


def is_hedged(text: str) -> bool:
    """True for a short comment that hedges, such as "Floor looked a little dirty"."""
    return bool(HEDGE.search(text or "")) and len((text or "").split()) < HEDGE_MAX_WORDS


def _clip(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _harsh(text: str) -> bool:
    return bool(HARSH.search(text or ""))


def _sentence(value) -> str:
    """One clean sentence, capitalised and ending in a full stop, or '' if unusable."""
    text = _clip(value, SUGGESTION_LIMIT) if isinstance(value, str) else ""
    if len(text) < SUGGESTION_MIN:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def standard_action(item) -> tuple[str, tuple[str, ...], str]:
    """Neutral corrective action built only from the standard's own wording."""
    return (f"Bring \"{item.title}\" back in line with the brand standard.",
            (f"Review the standard for {item.title.lower()} with the team on duty.",
             "Correct the issue recorded in this finding.",
             "Check the area again and confirm it meets the standard."),
            item.standard)


def _ai_action(ai: dict) -> tuple[str, tuple[str, ...], str] | None:
    """The AI's action if it is complete and neutral in tone, otherwise None."""
    what, done = _clip(ai.get("what_to_fix"), ACTION_LIMIT), _clip(ai.get("done_when"), ACTION_LIMIT)
    steps: list[str] = []
    for st in ai.get("steps") if isinstance(ai.get("steps"), list) else []:
        text = _clip(st, STEP_LIMIT) if isinstance(st, str) else ""
        if len(text) >= 4 and _squash(text) not in {_squash(x) for x in steps}:
            steps.append(text)
    steps = steps[:MAX_STEPS]
    if len(what) < 8 or len(done) < 8 or len(steps) < MIN_STEPS:
        return None
    return what, tuple(steps), done


def deadline_for(severity: str | None, standards: Standards) -> int | None:
    if severity is None:
        return None
    return standards.deadline_hours["high" if severity == CRITICAL else severity]


def with_consultant_severity(result: "TriageResult", choices: dict, standards: Standards) -> "TriageResult":
    """Apply the consultant's severity choices. Critical items keep the standard's rule;
    every deadline still comes from the standard's timeline for the chosen severity."""
    out = []
    for f in result.findings:
        sev = choices.get(f.item_id)
        if f.severity_source != "rule" and sev in SEVERITIES and sev != f.severity:
            f = replace(f, severity=sev, severity_source="consultant", suggested_severity=f.severity,
                        deadline_hours=deadline_for(sev, standards))
        out.append(f)
    return replace(result, findings=out)


def _quotes(raw, evidence_text: str, counter: list[int]) -> list[str]:
    out: list[str] = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, str):
            continue
        if quote_in_text(q, evidence_text):
            clean = re.sub(r"\s+", " ", q).strip()
            if _squash(clean) not in {_squash(x) for x in out}:
                out.append(clean)
        else:
            counter[0] += 1
    return out[:MAX_QUOTES]


def validate_triage(raw, audit: AuditInput, standards: Standards) -> TriageResult:
    """Turn the AI's raw JSON into a safe TriageResult. Raises TriageParseError if unusable."""
    if not isinstance(raw, dict):
        raise TriageParseError("The AI reply was not a JSON object.")
    for key in ("findings", "consistency_flags", "field_feedback"):
        if key in raw and not isinstance(raw[key], list):
            raise TriageParseError(f"The AI reply had a malformed '{key}' section.")

    evidence_text = audit.evidence_text()
    items = {i.id: i for i in standards.items}
    marks = {iid: (audit.checklist[iid].response if iid in audit.checklist else None) for iid in items}
    dropped = [0]
    result = TriageResult()
    missing_detail: list[str] = []

    # ---- findings: one per Fail item, always, whatever the AI did -----------------
    ai_by_item: dict[str, dict] = {}
    for f in raw.get("findings", []):
        if isinstance(f, dict) and f.get("item_id") in items and marks[f["item_id"]] == FAIL:
            ai_by_item.setdefault(f["item_id"], f)

    for item in standards.items:
        if marks[item.id] != FAIL:
            continue
        ai = ai_by_item.get(item.id, {})
        quotes = _quotes(ai.get("evidence"), evidence_text, dropped)
        comment = (audit.checklist[item.id].comment or "").strip()
        if not quotes and comment:
            quotes = [re.sub(r"\s+", " ", comment)]   # the consultant's own words, verbatim
        needs_detail = not quotes

        sev = str(ai.get("severity", "")).strip().lower()
        if item.critical:
            severity, source = CRITICAL, "rule"
        elif sev in SEVERITIES:
            severity, source = sev, "ai"
        else:
            severity, source = None, "none"

        summary = _clip(ai.get("summary"), SUMMARY_LIMIT)
        if _harsh(summary):
            summary, result.tone_replaced = "", result.tone_replaced + 1
        summary = summary or f"Marked Fail: {item.title}."

        # With no supporting text, the AI has nothing to base specifics on: use the standard.
        action = None if needs_detail else _ai_action(ai)
        if action and _harsh(" ".join((action[0], *action[1], action[2]))):
            action, result.tone_replaced = None, result.tone_replaced + 1
        what, steps, done = action or standard_action(item)

        result.findings.append(Finding(
            item.id, item.title, item.category_id, severity, source, summary, tuple(quotes), needs_detail,
            what, steps, done, "ai" if action else "standard", deadline_for(severity, standards)))
        if needs_detail:
            missing_detail.append(item.id)

    # ---- consistency flags: only Pass / N/A items, only with a real quote ---------
    seen_flags: set[str] = set()
    for fl in raw.get("consistency_flags", []):
        if len(result.flags) >= MAX_FLAGS:
            break
        if not isinstance(fl, dict):
            continue
        iid, quote = fl.get("item_id"), fl.get("quote")
        if iid not in items or marks[iid] not in (PASS, NA) or iid in seen_flags:
            continue
        if not isinstance(quote, str) or not quote_in_text(quote, evidence_text):
            dropped[0] += 1
            continue
        note = _clip(fl.get("note"), NOTE_LIMIT)
        if _harsh(note):
            note, result.tone_replaced = "", result.tone_replaced + 1
        note = note or "Your text may not match this mark. Worth double-checking."
        seen_flags.add(iid)
        result.flags.append(Flag(iid, items[iid].title, marks[iid], re.sub(r"\s+", " ", quote).strip(), note))

    # ---- field feedback: anchored to the field its quote really comes from -------
    # The AI says which field a note belongs to, but code decides: the quoted words must
    # appear in that field's own text. If they appear in a different field, the note moves
    # there; if they appear nowhere, it is dropped. One note per field or Fail item.
    field_text = {("notes", None): audit.notes, ("photo", None): audit.photo_description}
    field_text.update({("item", iid): audit.checklist[iid].comment
                       for iid in items if marks[iid] == FAIL and audit.checklist[iid].comment.strip()})
    targets: set[tuple[str, str | None]] = set()
    ai_count = 0
    for fb in raw.get("field_feedback", []):
        if ai_count >= MAX_FEEDBACK:
            break
        if not isinstance(fb, dict):
            continue
        quote = fb.get("quote") if isinstance(fb.get("quote"), str) else ""
        fld = str(fb.get("field", "")).strip().lower()
        claimed = (fld, fb.get("item_id") if fld == "item" else None)
        homes = [t for t, text in field_text.items() if quote_in_text(quote, text)]
        if not homes:
            dropped[0] += 1 if quote.strip() else 0
            continue
        target = claimed if claimed in homes else homes[0]
        suggestion = _sentence(fb.get("suggestion"))
        if not suggestion or target in targets:
            continue
        if _harsh(suggestion):
            result.tone_replaced += 1
            continue
        targets.add(target)
        result.feedback.append(Feedback(target[0], suggestion,
                                        re.sub(r"\s+", " ", quote).strip(), target[1], "ai"))
        ai_count += 1

    # A Fail with nothing written to support it always gets a note, AI or not.
    for iid in missing_detail:
        if ("item", iid) not in targets:
            result.feedback.append(Feedback("item", SYSTEM_SUGGESTION, "", iid, "system"))
            targets.add(("item", iid))

    # A short, hedged Fail comment always gets a note too, in case the AI missed it.
    for iid in items:
        comment = (audit.checklist[iid].comment or "").strip() if marks[iid] == FAIL else ""
        if comment and ("item", iid) not in targets and is_hedged(comment):
            result.feedback.append(Feedback("item", HEDGE_SUGGESTION, re.sub(r"\s+", " ", comment), iid, "system"))
            targets.add(("item", iid))

    order = {"notes": 0, "photo": 1}
    position = {i.id: n for n, i in enumerate(standards.items)}
    result.feedback.sort(key=lambda f: (order.get(f.field, 2), position.get(f.item_id, -1)))

    result.dropped_quotes = dropped[0]
    return result
