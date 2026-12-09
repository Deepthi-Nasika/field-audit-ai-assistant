import json

import pytest
import requests

from engine import llm
from engine.llm import GroqError, QuotaGuard, chat_json, estimate_tokens, get_api_key, parse_quota

KEY = "gsk_test_key_do_not_use_1234567890"
MSGS = [{"role": "system", "content": "s"}, {"role": "user", "content": "hello"}]


class Resp:
    def __init__(self, status=200, content='{"ok": true}', headers=None, body=None):
        self.status_code = status
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self._body = body if body is not None else {
            "model": "openai/gpt-oss-120b",
            "choices": [{"message": {"content": content}}],
            "usage": {"total_tokens": 321},
        }

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def guard(clock=None):
    c = clock or Clock()
    return QuotaGuard(clock=c.now, sleep=c.sleep), c


def poster(*responses):
    calls = []
    queue = list(responses)

    def post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    post.calls = calls
    return post


OK_HEADERS = {"x-ratelimit-remaining-requests": "990", "x-ratelimit-limit-requests": "1000",
              "x-ratelimit-remaining-tokens": "7000", "x-ratelimit-limit-tokens": "8000",
              "x-ratelimit-reset-requests": "2m1s", "x-ratelimit-reset-tokens": "5s"}


def test_parse_quota_reads_groq_headers():
    q = parse_quota(OK_HEADERS, now=5.0)
    assert (q.remaining_requests, q.limit_requests, q.remaining_tokens, q.limit_tokens) == (990, 1000, 7000, 8000)
    assert q.reset_tokens == "5s" and q.updated_at == 5.0
    assert "990 of 1000 requests left today" in q.summary()


def test_parse_quota_with_missing_or_junk_headers():
    q = parse_quota({"x-ratelimit-remaining-requests": "abc"}, now=1)
    assert q.remaining_requests is None and q.remaining_tokens is None
    assert "not known" in llm.Quota().summary()


def test_request_body_is_json_mode_low_reasoning_deterministic():
    g, _ = guard()
    post = poster(Resp(headers=OK_HEADERS))
    chat_json(MSGS, guard=g, post=post, api_key=KEY)
    body = post.calls[0]["json"]
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0 and body["reasoning_effort"] == "low"
    assert body["max_completion_tokens"] == llm.MAX_COMPLETION_TOKENS
    assert body["model"] == llm.MODEL == "openai/gpt-oss-120b"
    assert post.calls[0]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert post.calls[0]["timeout"] == llm.TIMEOUT_S


def test_success_returns_content_usage_and_updates_the_guard():
    g, _ = guard()
    r = chat_json(MSGS, guard=g, post=poster(Resp(headers=OK_HEADERS)), api_key=KEY)
    assert json.loads(r.content) == {"ok": True}
    assert r.usage["total_tokens"] == 321 and r.quota.remaining_requests == 990
    assert g.calls_made == 1 and g.quota.remaining_tokens == 7000


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.setattr(llm, "get_api_key", lambda: None)
    post = poster()
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=guard()[0], post=post)
    assert e.value.kind == "no_key" and not post.calls


def test_placeholder_and_blank_keys_do_not_count(monkeypatch, tmp_path):
    f = tmp_path / "secrets.toml"
    monkeypatch.setattr("engine.secrets.SECRETS_PATH", f)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr("streamlit.secrets", {}, raising=False)
    f.write_text('GROQ_API_KEY = "paste-your-groq-key-here"\n')
    assert get_api_key() is None
    f.write_text('GROQ_API_KEY = "   "\n')
    assert get_api_key() is None
    f.write_text(f'GROQ_API_KEY = "{KEY}"\n')
    assert get_api_key() == KEY


def test_env_var_wins(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    assert get_api_key() == KEY


def test_refuses_when_daily_requests_nearly_used():
    g, _ = guard()
    g.record(parse_quota({"x-ratelimit-remaining-requests": "10", "x-ratelimit-remaining-tokens": "9000"}, now=1000.0))
    post = poster()
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert e.value.kind == "quota" and "daily" in e.value.message and not post.calls


def test_refuses_when_call_will_not_fit_the_minute_allowance():
    g, c = guard()
    g.record(parse_quota({"x-ratelimit-remaining-requests": "500", "x-ratelimit-remaining-tokens": "2000"}, now=c.t))
    post = poster()
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert e.value.kind == "quota" and "minute" in e.value.message and not post.calls


def test_stale_token_reading_is_ignored_after_the_minute_refills():
    g, c = guard()
    g.record(parse_quota({"x-ratelimit-remaining-requests": "500", "x-ratelimit-remaining-tokens": "2000"}, now=c.t))
    c.t += 61
    post = poster(Resp(headers=OK_HEADERS))
    chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert len(post.calls) == 1


def test_first_call_is_allowed_when_nothing_is_known_yet():
    g, _ = guard()
    post = poster(Resp())
    assert chat_json(MSGS, guard=g, post=post, api_key=KEY).content


def test_calls_are_spaced_out():
    g, c = guard()
    post = poster(Resp(headers=OK_HEADERS), Resp(headers=OK_HEADERS))
    chat_json(MSGS, guard=g, post=post, api_key=KEY)
    c.t += 1.0
    chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert c.slept and abs(c.slept[0] - 2.0) < 1e-6


def test_429_reports_wait_and_pauses_later_calls_without_calling():
    g, c = guard()
    post = poster(Resp(429, headers={"retry-after": "30"}))
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert e.value.kind == "rate_limited" and e.value.retry_after == 30
    with pytest.raises(GroqError) as e2:
        chat_json(MSGS, guard=g, post=post, api_key=KEY)
    assert e2.value.kind == "quota" and len(post.calls) == 1        # second call never left the building
    c.t += 31
    post2 = poster(Resp(headers=OK_HEADERS))
    assert chat_json(MSGS, guard=g, post=post2, api_key=KEY).content


def test_429_without_retry_after_waits_a_minute():
    g, _ = guard()
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=g, post=poster(Resp(429)), api_key=KEY)
    assert e.value.retry_after == 60


@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (404, "model"), (400, "http"), (500, "http")])
def test_http_errors_map_to_kinds(status, kind):
    g, _ = guard()
    with pytest.raises(GroqError) as e:
        chat_json(MSGS, guard=g, post=poster(Resp(status, body={"error": {"message": "nope"}})), api_key=KEY)
    assert e.value.kind == kind


def test_timeout_and_network_errors():
    for exc, kind in [(requests.Timeout(), "timeout"), (requests.ConnectionError(), "network")]:
        with pytest.raises(GroqError) as e:
            chat_json(MSGS, guard=guard()[0], post=poster(exc), api_key=KEY)
        assert e.value.kind == kind


def test_unreadable_or_empty_replies():
    for resp in (Resp(body=ValueError("x")), Resp(body={"choices": []}), Resp(content="   ")):
        with pytest.raises(GroqError) as e:
            chat_json(MSGS, guard=guard()[0], post=poster(resp), api_key=KEY)
        assert e.value.kind == "bad_response"


def test_the_key_never_appears_in_any_error_message():
    cases = [Resp(401, body={"error": {"message": f"bad key {KEY}"}}), Resp(429), Resp(500, body={"error": {"message": "x"}})]
    for resp in cases:
        with pytest.raises(GroqError) as e:
            chat_json(MSGS, guard=guard()[0], post=poster(resp), api_key=KEY)
        assert KEY not in e.value.message and KEY not in str(e.value)


def test_token_estimate_is_generous():
    assert estimate_tokens(MSGS) >= llm.MAX_COMPLETION_TOKENS
    big = [{"role": "user", "content": "x" * 3000}]
    assert estimate_tokens(big) == 1000 + llm.MAX_COMPLETION_TOKENS
