"""Shared builders for tests."""
from engine.models import AuditInput, ChecklistEntry
from engine.registry import load_registry

REG = load_registry()
GOLF = REG.standard("golf_club", "full_audit")
ALL_IDS = [i.id for i in GOLF.items]


def audit(marks=None, default="Pass", comments=None, notes="", photo=""):
    """AuditInput for the golf standard. `marks` overrides per item id."""
    marks = marks or {}
    comments = comments or {}
    return AuditInput(
        checklist={i: ChecklistEntry(marks.get(i, default), comments.get(i, "")) for i in ALL_IDS},
        notes=notes,
        photo_description=photo,
    )


def fake_ai(monkeypatch, *replies, error=None):
    """Replace the Groq call with canned JSON replies (the last one repeats).

    `error=(GroqError, n)` raises that error on the first n calls. Returns the list of
    prompts sent, one per call, so tests can count calls and inspect what was sent.
    """
    import json
    import time

    from engine import llm
    from engine.llm import LLMResult, Quota

    calls = []

    def chat(messages, **_):
        calls.append(messages)
        if error and len(calls) <= error[1]:
            raise error[0]
        r = replies[min(len(calls) - 1, len(replies) - 1)]
        quota = Quota(remaining_requests=1000 - len(calls), limit_requests=1000,
                      remaining_tokens=7000, limit_tokens=8000, updated_at=time.time())
        llm.GUARD.record(quota)
        return LLMResult(json.dumps(r), "openai/gpt-oss-120b", {"total_tokens": 800}, quota)

    monkeypatch.setattr(llm, "chat_json", chat)
    return calls


def place_json(reviews, rating=4.0, count=382):
    """A Place Details (New) reply. `reviews` = [(stars, days_ago, text), ...]."""
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    return {
        "id": "ChIJidBnzN4f9YgR1h0vjjRg_10",
        "displayName": {"text": "Wolf Creek Golf Club"},
        "formattedAddress": "3000 Union Rd SW, Atlanta, GA 30331, USA",
        "rating": rating, "userRatingCount": count,
        "googleMapsUri": "https://maps.google.com/?cid=1",
        "reviews": [{
            "rating": stars,
            "text": {"text": text},
            "publishTime": (now - timedelta(days=days)).isoformat().replace("+00:00", "Z"),
            "relativePublishTimeDescription": f"{days} days ago",
            "authorAttribution": {"displayName": f"Reviewer {n}", "uri": f"https://maps.google.com/u/{n}"},
            "googleMapsUri": f"https://maps.google.com/r/{n}",
        } for n, (stars, days, text) in enumerate(reviews, 1)],
    }


def fake_places(monkeypatch, data=None, error=None):
    """Replace the Google Place Details call. Returns the list of place_ids requested."""
    from engine import places

    calls = []

    def fetch(place_id, **kw):
        calls.append(place_id)
        if error:
            raise error
        return places.parse_details(data, kw.get("fetched_at", ""))

    monkeypatch.setattr(places, "fetch_reviews", fetch)
    return calls
