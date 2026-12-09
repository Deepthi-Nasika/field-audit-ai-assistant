"""Google Places API (New): find a place, fetch its public reviews, keep the recent ones.

What Google allows, and what this module does about it:
- Place Details returns at most 5 reviews, chosen by Google as "most relevant", not the
  newest, and there is no way to ask for more, for older ones or for low ratings only.
- So the reviews are a small sample. This module keeps the ones from the 3 months before
  the visit and reports exactly how many Google returned, how many were recent, and the
  place's overall rating, so the screen can say plainly what the sample is.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import requests

from engine.secrets import read_secret

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"
SEARCH_FIELDS = "places.id,places.displayName,places.formattedAddress"
DETAILS_FIELDS = "id,displayName,formattedAddress,rating,userRatingCount,reviews,googleMapsUri"
TIMEOUT_S = 20
WINDOW_DAYS = 90          # "roughly the last three months"
LOW_STARS = 2             # 1-2 stars counts as a low-rating review
GOOGLE_REVIEW_CAP = 5     # the most Google will return


class PlacesError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind          # no_key | not_found | auth | quota | http | network | bad_response
        self.message = message


@dataclass(frozen=True)
class Review:
    ref: str                       # R1..R5, used to tie AI themes back to a review
    rating: int | None
    text: str
    published: datetime | None
    relative_time: str             # Google's own wording, e.g. "a month ago"
    author: str
    author_uri: str
    review_uri: str

    @property
    def low(self) -> bool:
        return self.rating is not None and self.rating <= LOW_STARS


@dataclass(frozen=True)
class PlaceReviews:
    place_id: str
    name: str
    address: str
    rating: float | None
    rating_count: int | None
    maps_uri: str
    reviews: tuple[Review, ...] = field(default_factory=tuple)   # everything Google returned
    fetched_at: str = ""


def get_places_key() -> str | None:
    return read_secret("GOOGLE_PLACES_API_KEY")


def _raise_for(resp) -> None:
    if resp.status_code == 200:
        return
    try:
        err = resp.json().get("error", {})
        status, detail = err.get("status", ""), str(err.get("message", ""))[:160]
    except ValueError:
        status, detail = "", ""
    if resp.status_code == 429 or status == "RESOURCE_EXHAUSTED":
        raise PlacesError("quota", "Google's daily limit for this key has been reached. Reviews will be back tomorrow.")
    if resp.status_code in (401, 403):
        raise PlacesError("auth", "Google rejected the Places key. Check that Places API (New) is enabled for it.")
    if resp.status_code == 404:
        raise PlacesError("not_found", "Google couldn't find this place.")
    raise PlacesError("http", f"Google returned an error ({resp.status_code}). {detail}".strip())


def _call(method, url, key, fields, **kw):
    try:
        resp = method(url, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": fields}, timeout=TIMEOUT_S, **kw)
    except requests.Timeout:
        raise PlacesError("network", "Google took too long to answer.") from None
    except requests.RequestException:
        raise PlacesError("network", "Couldn't reach Google.") from None
    _raise_for(resp)
    try:
        return resp.json()
    except ValueError:
        raise PlacesError("bad_response", "Google's reply couldn't be read.") from None


def find_place_id(query: str, *, key: str | None = None, post=None) -> str:
    """Resolve a place_id from a name + address search (used only when the id isn't saved)."""
    key = key or get_places_key()
    if not key:
        raise PlacesError("no_key", "Google reviews aren't set up on this deployment (no Places key found).")
    data = _call(post or requests.post, SEARCH_URL, key, SEARCH_FIELDS, json={"textQuery": query})
    places = data.get("places") or []
    if not places or not places[0].get("id"):
        raise PlacesError("not_found", "Google found no place matching this name and address.")
    return places[0]["id"]


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_details(data: dict, fetched_at: str = "") -> PlaceReviews:
    if not isinstance(data, dict) or not data.get("id"):
        raise PlacesError("bad_response", "Google's reply didn't include the place.")
    reviews = []
    for n, rv in enumerate((data.get("reviews") or [])[:GOOGLE_REVIEW_CAP], 1):
        if not isinstance(rv, dict):
            continue
        text = ((rv.get("text") or rv.get("originalText") or {}).get("text") or "").strip()
        rating = rv.get("rating")
        author = rv.get("authorAttribution") or {}
        reviews.append(Review(
            ref=f"R{n}",
            rating=int(rating) if isinstance(rating, (int, float)) else None,
            text=text,
            published=_parse_time(rv.get("publishTime")),
            relative_time=str(rv.get("relativePublishTimeDescription") or ""),
            author=str(author.get("displayName") or "A Google user"),
            author_uri=str(author.get("uri") or ""),
            review_uri=str(rv.get("googleMapsUri") or ""),
        ))
    rating = data.get("rating")
    count = data.get("userRatingCount")
    return PlaceReviews(
        place_id=data["id"],
        name=(data.get("displayName") or {}).get("text", ""),
        address=data.get("formattedAddress", ""),
        rating=float(rating) if isinstance(rating, (int, float)) else None,
        rating_count=int(count) if isinstance(count, (int, float)) else None,
        maps_uri=data.get("googleMapsUri", ""),
        reviews=tuple(reviews),
        fetched_at=fetched_at,
    )


def fetch_reviews(place_id: str, *, key: str | None = None, get=None, fetched_at: str = "") -> PlaceReviews:
    """One Place Details call (billed as Place Details Enterprise + Atmosphere)."""
    key = key or get_places_key()
    if not key:
        raise PlacesError("no_key", "Google reviews aren't set up on this deployment (no Places key found).")
    return parse_details(_call(get or requests.get, DETAILS_URL.format(place_id=place_id), key, DETAILS_FIELDS),
                         fetched_at)


def in_window(reviews, visit_at: datetime, days: int = WINDOW_DAYS) -> tuple[list[Review], int, int]:
    """(reviews from the `days` before the visit, how many were older, how many had no date)."""
    start = visit_at - timedelta(days=days)
    recent, older, undated = [], 0, 0
    for rv in reviews:
        if rv.published is None:
            undated += 1
        elif start <= rv.published <= visit_at + timedelta(days=1):
            recent.append(rv)
        else:
            older += 1
    return recent, older, undated
