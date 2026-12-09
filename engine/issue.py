"""Issuing a compliance assessment: freeze the reviewed draft into one audit record.

The record is plain JSON-safe data and is the full audit trail for the compliance team
(AI trail, internal checks, SHA-256 of the content). `franchisee_report` picks from it only
what the franchisee needs; the issued screen and the PDF are both drawn from that one view,
so they can never disagree.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime

from engine import review_themes
from engine.models import AuditInput
from engine.report import Report
from engine.triage import PROMPT_VERSION as REVIEW_PROMPT

SCHEMA = "field-audit-record/1"
GAP_TEXT = "Details to be confirmed by your field consultant."
NO_DEADLINE_TEXT = "Deadline to be confirmed by your field consultant."

HOW_IT_WAS_MADE = (      # for the compliance team's record (trail), not the franchisee report
    "The field consultant inspected the location in person, marked every checklist item and chose "
    "the audit status. An AI assistant helped write the findings and draft the corrective actions "
    "from the consultant's own notes. Every quote is checked word for word against those notes, "
    "the AI cannot add, remove or change a finding, critical items and all deadlines are set by the "
    "brand standard's rules, and the AI never decides the outcome."
)
FRANCHISEE_HOW_MADE = (
    "Your field consultant visited the location in person, checked each item against the brand standard "
    "and marked it Pass, Fail or N/A, recorded notes on what they saw, confirmed the severity of each "
    "finding, and chose the audit status. "
    "Each corrective action comes from an item marked Fail, and its deadline follows the brand "
    "standard's timeline for that severity level."
)
QUESTIONS_TEXT = ("If anything in this report looks wrong or unclear, please contact your field consultant. "
                  "Any finding can be reviewed together before the deadlines apply.")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="minutes") if dt else None


def _when(dt: datetime | None) -> str:
    return f"{dt:%a %d %b %Y, %I:%M %p} ET" if dt else "not recorded"


def _due_text(a) -> str:
    if a.due_at is None:
        return NO_DEADLINE_TEXT
    return f"Within {a.finding.deadline_hours} hours: by {a.due_at:%a %d %b %Y, %I:%M %p} ET"


def content_hash(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def build_record(report: Report, audit: AuditInput, *, version: int, issued_at: datetime,
                 record_id: str | None = None, supersedes: str | None = None) -> dict:
    """Everything needed to show, print, download and later explain this assessment."""
    if report.decision is None:
        raise ValueError("An assessment can't be issued until the consultant chooses a decision.")
    r, sc, std, loc = report, report.score, report.standards, report.location
    items = {i.id: i for i in std.items}
    record = {
        "schema": SCHEMA,
        "record_id": record_id or uuid.uuid4().hex[:10].upper(),
        "version": version,
        "supersedes": supersedes,          # the record id this version replaces, if any
        "issued_at": _iso(issued_at),
        "issued_text": _when(issued_at),
        "location": {"id": loc.id, "name": loc.name, "address": loc.address, "place_id": loc.place_id},
        "standard": {"type": std.type_name, "id": std.standard_id, "name": std.standard_name,
                     "brand": std.brand, "version": std.version, "min_pass_pct": std.min_pass_pct,
                     "deadline_hours": dict(std.deadline_hours)},
        "visit_at": _iso(r.visit_at),
        "visit_text": _when(r.visit_at),
        "summary": r.summary,
        "result": {
            "decision": r.decision,
            "decided_by": "field consultant",
            "decision_note": r.decision_note,
            "rules_suggested": sc.suggested_status,
            "rules_reasons": list(sc.reasons),
            "differs_from_rules": r.differs_from_rules,
            "score_pct": None if sc.pct is None else round(sc.pct, 1),
            "passed": sc.passed, "failed": sc.failed, "na": sc.na,
            "categories": [{"id": c.category_id, "name": c.name, "passed": c.passed, "failed": c.failed,
                            "na": c.na, "pct": None if c.pct is None else round(c.pct)} for c in sc.categories],
        },
        "actions": [{
            "number": n,
            "item_id": a.finding.item_id,
            "item": a.finding.item_title,
            "standard": items[a.finding.item_id].standard,
            "category": a.category,
            "severity": a.finding.severity,
            "severity_set_by": {"rule": "standard's rule", "ai": "AI suggestion",
                                "consultant": "consultant", "none": "not rated"}[a.finding.severity_source],
            "ai_suggested_severity": (a.finding.suggested_severity
                                      if a.finding.severity_source == "consultant" else a.finding.severity
                                      if a.finding.severity_source == "ai" else None),
            "found": a.finding.summary,
            "comment": (audit.checklist[a.finding.item_id].comment or "").strip()
                       if a.finding.item_id in audit.checklist else "",
            "evidence": list(a.finding.evidence),
            "detail_recorded": not a.finding.needs_detail,
            "what_to_fix": a.finding.what_to_fix,
            "steps": list(a.finding.steps),
            "done_when": a.finding.done_when,
            "action_wording": "AI draft, checked" if a.finding.action_source == "ai" else "from the standard",
            "deadline_hours": a.finding.deadline_hours,
            "due_at": _iso(a.due_at),
            "due_text": _due_text(a),
        } for n, a in enumerate(r.actions, 1)],
        "customers": review_themes.to_json(r.customers) if r.customers else None,
        "observations": {"notes": r.notes, "photo_description": r.photo_description},
        "internal": {   # for the audit trail only; not shown to the franchisee
            "consistency_flags": [{"item_id": f.item_id, "item": f.item_title, "mark": f.mark,
                                   "quote": f.quote, "note": f.note} for f in r.flags],
            "checklist": {iid: {"mark": e.response, "comment": e.comment} for iid, e in audit.checklist.items()},
            "input_fingerprint": audit.fingerprint(),
        },
        "trail": {
            "how_it_was_made": HOW_IT_WAS_MADE,
            "review_model": r.ai.model,
            "review_prompt": r.ai.prompt_version or REVIEW_PROMPT,
            "reviewed_at": r.ai.reviewed_at,
            "ai_unavailable": r.ai.error,
            "quotes_set_aside": r.ai.dropped_quotes,
            "wording_replaced": r.ai.tone_replaced,
            "findings_without_detail": r.gaps,
        },
        "questions": QUESTIONS_TEXT,
    }
    record["sha256"] = content_hash(record)
    return record


# ---- the franchisee's view of the record --------------------------------------------------

SECTIONS = ("Summary", "Severity/risk classification per audit category", "Consultant observations",
            "Corrective action plan", "How this report was made")
SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
TBC = "To be confirmed"


def _brand(name: str) -> str:
    return re.sub(r"\s*\(illustrative\)", "", name or "").strip()


def _due(a: dict) -> str:
    if not a.get("due_at"):
        return NO_DEADLINE_TEXT
    return f"Within {a['deadline_hours']} hours: by {datetime.fromisoformat(a['due_at']):%a %d %b %Y, %I:%M %p} ET"


def _severity(sev: str | None) -> str:
    return sev.capitalize() if sev else TBC


def _reviews_note(cust: dict | None) -> str:
    if not cust:
        return ""
    if cust["status"] != "ok":
        return (cust.get("message") or "Google reviews were not available for this visit.")
    return ("Customer comments come from public reviews on Google Maps, written by customers, not by your "
            "field consultant. Google shows at most 5 reviews per location, chosen by Google as the most "
            "relevant, and only those from the 3 months before the visit are used here. They give context "
            "and do not change the score, the audit status or the actions.")


def _customer_cell(cust: dict | None, category_id: str | None) -> list[str]:
    if not cust or cust["status"] != "ok":
        return ["Not available"]
    said = [f"{t['summary']} ({t['reviews']} review{'s' if t['reviews'] != 1 else ''})"
            for t in cust["themes"] if t["category_id"] == category_id]
    return said or ["No comments"]


def franchisee_report(record: dict) -> dict:
    """Only what the franchisee needs, in reading order. No AI trail, flags, hashes or rule versions."""
    r, res, std = record, record["result"], record["standard"]
    cust = r.get("customers")
    actions = r["actions"]

    if res["score_pct"] is None:
        score_text, summary = "Not scorable (every item was marked N/A)", \
            "Every item was marked N/A, so there is nothing to score for this visit."
    else:
        score_text = f"{res['score_pct']:.1f}% (minimum {std['min_pass_pct']:g}%)"
        scored = res["passed"] + res["failed"]
        summary = f"{res['passed']} of {scored} scored items passed ({res['score_pct']:.1f}%, " \
                  f"minimum {std['min_pass_pct']:g}%)."
        if res["na"]:
            summary += f" {res['na']} item{' was' if res['na'] == 1 else 's were'} marked N/A and left out of the score."
        if not actions:
            summary += " No corrective actions are needed."

    rows = []
    for c in res["categories"]:
        mine = [a for a in actions if a["category"] == c["name"]]
        if not mine:
            risk = "None"
        elif all(a["severity"] for a in mine):
            risk = _severity(max(mine, key=lambda a: SEVERITY_RANK.get(a["severity"], 0))["severity"])
        else:
            risk = TBC
        rows.append({"category": c["name"], "passed": c["passed"], "failed": c["failed"], "na": c["na"],
                     "score": "n/a" if c["pct"] is None else f"{c['pct']}%", "risk": risk,
                     "consultant_notes": [a["comment"] or GAP_TEXT for a in mine] or ["No issues noted"],
                     "customers": _customer_cell(cust, c["id"])})
    if cust and cust["status"] == "ok" and any(t["category_id"] is None for t in cust["themes"]):
        rows.append({"category": "Other comments", "passed": "", "failed": "", "na": "", "score": "", "risk": "",
                     "consultant_notes": [""], "customers": _customer_cell(cust, None)})

    return {
        "title": "Compliance Assessment",
        "location": f"{r['location']['name']} · {r['location']['address']}",
        "standard": f"{std['type']} · {std['name']} · {_brand(std['brand'])}",
        "visit": r["visit_text"],
        "issued": r["issued_text"],
        "status": res["decision"],
        "score": score_text,
        "decision_note": res["decision_note"],
        "sections": SECTIONS,
        "summary": summary,
        "summary_actions": [f"{a['item']}: due by {datetime.fromisoformat(a['due_at']):%a %d %b %Y, %I:%M %p} ET"
                            if a.get("due_at") else f"{a['item']}: {NO_DEADLINE_TEXT.lower()}" for a in actions],
        "categories": rows,
        "show_customers": cust is not None,
        "reviews_note": _reviews_note(cust),
        "maps_uri": (cust.get("place") or {}).get("maps_uri") if cust else None,
        "observations": r["observations"],
        "actions": [{"number": a["number"], "problem": a["item"], "category": a["category"],
                     "detail": a["found"] if a["detail_recorded"] else f"{a['found']} {GAP_TEXT}".strip(),
                     "severity": _severity(a["severity"]), "what_to_do": a["what_to_fix"],
                     "by_when": _due(a), "steps": a["steps"]} for a in actions],
        "how_made": FRANCHISEE_HOW_MADE,
        "questions": r["questions"],
        "footer": f"Record {r['record_id']} · version {r['version']}",
    }


def to_json_bytes(record: dict) -> bytes:
    return json.dumps(record, indent=2, ensure_ascii=False).encode("utf-8")


def file_stem(record: dict) -> str:
    day = (record.get("issued_at") or "")[:10]
    return f"compliance-assessment_{record['location']['id']}_{day}_{record['record_id']}_v{record['version']}"
