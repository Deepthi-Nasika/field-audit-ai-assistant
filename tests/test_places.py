from datetime import datetime, timedelta, timezone

import pytest

from engine import places
from engine.places import PlacesError, fetch_reviews, find_place_id, in_window, parse_details
from tests.helpers import place_json

VISIT = datetime.now(timezone.utc)


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def http(resp, calls):
    def call(url, **kw):
        calls.append((url, kw))
        if isinstance(resp, Exception):
            raise resp
        return resp
    return call


# ---- parsing ---------------------------------------------------------------

def test_parse_details_reads_rating_reviews_and_attribution():
    p = parse_details(place_json([(5, 10, "Great greens."), (2, 30, "Restrooms were dirty.")]))
    assert (p.name, p.rating, p.rating_count) == ("Wolf Creek Golf Club", 4.0, 382)
    assert [r.ref for r in p.reviews] == ["R1", "R2"]
    r2 = p.reviews[1]
    assert r2.rating == 2 and r2.low and r2.text == "Restrooms were dirty."
    assert r2.author == "Reviewer 2" and r2.review_uri.endswith("/r/2") and r2.published.tzinfo


def test_parse_details_never_keeps_more_than_five():
    p = parse_details(place_json([(4, d, f"Review {d}") for d in range(8)]))
    assert len(p.reviews) == 5


def test_parse_details_tolerates_missing_fields():
    data = {"id": "x", "reviews": [{"rating": "five"}, None, {"publishTime": "not a date", "text": {}}]}
    p = parse_details(data)
    assert p.rating is None and p.rating_count is None and len(p.reviews) == 2
    assert all(r.published is None and r.text == "" for r in p.reviews)
    assert p.reviews[0].rating is None and p.reviews[0].author == "A Google user"


def test_place_with_no_reviews_is_fine():
    assert parse_details(place_json([])).reviews == ()


@pytest.mark.parametrize("bad", [{}, [], None, {"reviews": []}])
def test_reply_without_a_place_is_rejected(bad):
    with pytest.raises(PlacesError) as e:
        parse_details(bad)
    assert e.value.kind == "bad_response"


# ---- the 3-month window ----------------------------------------------------

def test_window_keeps_the_last_90_days_and_counts_the_rest():
    p = parse_details(place_json([(5, 5, "a"), (1, 89, "b"), (2, 91, "c"), (4, 400, "d")]))
    recent, older, undated = in_window(p.reviews, VISIT)
    assert [r.text for r in recent] == ["a", "b"] and older == 2 and undated == 0


def test_undated_reviews_are_left_out_and_counted():
    p = parse_details({"id": "x", "reviews": [{"rating": 1, "text": {"text": "bad"}}]})
    assert in_window(p.reviews, VISIT) == ([], 0, 1)


def test_window_is_relative_to_the_visit_not_today():
    p = parse_details(place_json([(1, 100, "old for today")]))
    visit_earlier = VISIT - timedelta(days=30)
    assert len(in_window(p.reviews, visit_earlier)[0]) == 1


# ---- calls -----------------------------------------------------------------

def test_no_key_means_no_call():
    calls = []
    with pytest.raises(PlacesError) as e:
        fetch_reviews("pid", get=http(Resp(), calls))
    assert e.value.kind == "no_key" and not calls


def test_details_call_sends_the_key_in_a_header_and_asks_only_for_needed_fields():
    calls = []
    p = fetch_reviews("pid", key="AIzaTEST", get=http(Resp(200, place_json([(5, 1, "ok")])), calls))
    url, kw = calls[0]
    assert url.endswith("/places/pid") and "AIzaTEST" not in url
    assert kw["headers"]["X-Goog-Api-Key"] == "AIzaTEST"
    assert kw["headers"]["X-Goog-FieldMask"] == places.DETAILS_FIELDS and "reviews" in places.DETAILS_FIELDS
    assert len(p.reviews) == 1


def test_find_place_id_uses_text_search():
    calls = []
    body = {"places": [{"id": "ChIJ123", "displayName": {"text": "Wolf Creek"}}]}
    assert find_place_id("Wolf Creek Golf Club, Atlanta", key="k", post=http(Resp(200, body), calls)) == "ChIJ123"
    assert calls[0][1]["json"] == {"textQuery": "Wolf Creek Golf Club, Atlanta"}


def test_find_place_id_with_no_match():
    with pytest.raises(PlacesError) as e:
        find_place_id("Nowhere", key="k", post=http(Resp(200, {}), []))
    assert e.value.kind == "not_found"


@pytest.mark.parametrize("resp,kind", [
    (Resp(403, {"error": {"status": "PERMISSION_DENIED", "message": "not enabled"}}), "auth"),
    (Resp(429, {"error": {"status": "RESOURCE_EXHAUSTED"}}), "quota"),
    (Resp(404, {}), "not_found"),
    (Resp(500, ValueError()), "http"),
    (Resp(200, ValueError()), "bad_response"),
])
def test_google_errors_become_plain_messages(resp, kind):
    with pytest.raises(PlacesError) as e:
        fetch_reviews("pid", key="k", get=http(resp, []))
    assert e.value.kind == kind and "AIza" not in e.value.message


def test_network_problems_are_reported_not_raised_raw():
    import requests
    for exc in (requests.Timeout(), requests.ConnectionError()):
        with pytest.raises(PlacesError) as e:
            fetch_reviews("pid", key="k", get=http(exc, []))
        assert e.value.kind == "network"


def test_saved_place_id_comes_from_the_locations_file():
    from engine.registry import load_registry
    reg = load_registry()
    assert reg.location("wolf-creek").place_id == "ChIJidBnzN4f9YgR1h0vjjRg_10"
    assert reg.location("sample-golf").place_id is None and not reg.location("sample-golf").live_reviews
