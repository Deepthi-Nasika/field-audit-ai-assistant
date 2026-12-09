"""Groq chat wrapper with a quota guard. Free tier: we never knowingly cross the limits.

Design rules:
  * The guard is process-wide, because every visitor to the public link shares one Groq quota.
  * Before each call we refuse if the last-known allowance is nearly used or the call won't fit.
  * No automatic retries. A 429 is reported and pauses further calls until it clears.
  * The API key is only ever placed in the Authorization header. It is never logged or returned.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass

import requests

from engine.secrets import read_secret

URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
REASONING_EFFORT = "low"
MAX_COMPLETION_TOKENS = 3000
TIMEOUT_S = 45

MIN_REQUESTS_LEFT = 10      # refuse when the daily request allowance is this low
TOKEN_MARGIN = 500          # extra headroom required on the per-minute token allowance
MIN_SPACING_S = 3.0         # minimum gap between calls, to stay under per-minute request limits
TOKEN_WINDOW_S = 60         # the per-minute token allowance refills after about this long



class GroqError(Exception):
    """Something went wrong talking to Groq. `message` is safe to show to a user."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class Quota:
    """What Groq last told us we have left. None = not known yet."""
    remaining_requests: int | None = None   # per day
    limit_requests: int | None = None
    remaining_tokens: int | None = None     # per minute
    limit_tokens: int | None = None
    reset_requests: str | None = None
    reset_tokens: str | None = None
    updated_at: float | None = None

    def summary(self) -> str:
        parts = []
        if self.remaining_requests is not None:
            lim = f" of {self.limit_requests}" if self.limit_requests is not None else ""
            parts.append(f"{self.remaining_requests}{lim} requests left today")
        if self.remaining_tokens is not None:
            lim = f" of {self.limit_tokens}" if self.limit_tokens is not None else ""
            parts.append(f"{self.remaining_tokens}{lim} tokens left this minute")
        return "; ".join(parts) if parts else "allowance not known yet (no call made)"


@dataclass(frozen=True)
class LLMResult:
    content: str
    model: str
    usage: dict
    quota: Quota


def _int(value) -> int | None:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def parse_quota(headers, now: float | None = None) -> Quota:
    g = headers.get
    return Quota(
        remaining_requests=_int(g("x-ratelimit-remaining-requests")),
        limit_requests=_int(g("x-ratelimit-limit-requests")),
        remaining_tokens=_int(g("x-ratelimit-remaining-tokens")),
        limit_tokens=_int(g("x-ratelimit-limit-tokens")),
        reset_requests=g("x-ratelimit-reset-requests"),
        reset_tokens=g("x-ratelimit-reset-tokens"),
        updated_at=time.time() if now is None else now,
    )


def estimate_tokens(messages: list[dict]) -> int:
    """Deliberately generous: ~3 characters per token, plus the full reply allowance."""
    chars = sum(len(m.get("content", "")) for m in messages)
    return chars // 3 + MAX_COMPLETION_TOKENS


class QuotaGuard:
    def __init__(self, clock=time.time, sleep=time.sleep):
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self.quota = Quota()
        self.calls_made = 0
        self._last_call = None
        self._blocked_until = 0.0

    def preflight(self, estimated_tokens: int) -> None:
        """Raise GroqError(kind='quota') if making this call could cross a limit."""
        with self._lock:
            now = self._clock()
            if now < self._blocked_until:
                wait = int(self._blocked_until - now) + 1
                raise GroqError("quota", f"The AI service asked us to pause. Please try again in about {wait}s.",
                                retry_after=wait)
            q = self.quota
            if q.remaining_requests is not None and q.remaining_requests <= MIN_REQUESTS_LEFT:
                raise GroqError("quota", "The daily AI allowance is nearly used up, so AI review is paused to "
                                         "stay within the free limits. Scoring still works.")
            fresh = q.updated_at is not None and now - q.updated_at < TOKEN_WINDOW_S
            if fresh and q.remaining_tokens is not None and q.remaining_tokens < estimated_tokens + TOKEN_MARGIN:
                raise GroqError("quota", "The AI allowance for this minute is nearly used. "
                                         "Please try again in a minute.", retry_after=TOKEN_WINDOW_S)
            if self._last_call is not None:
                gap = now - self._last_call
                if gap < MIN_SPACING_S:
                    self._sleep(MIN_SPACING_S - gap)
            self._last_call = self._clock()

    def record(self, quota: Quota) -> None:
        with self._lock:
            self.quota = quota
            self.calls_made += 1

    def block_for(self, seconds: float) -> None:
        with self._lock:
            self._blocked_until = self._clock() + max(seconds, 1)


GUARD = QuotaGuard()  # shared by every visitor to this process


def get_api_key() -> str | None:
    """Env var first, then Streamlit secrets, then the local secrets file. Placeholders don't count."""
    return read_secret("GROQ_API_KEY")


def _retry_after(resp) -> float | None:
    raw = resp.headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _short(text: str, limit: int = 160) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


def chat_json(messages: list[dict], *, guard: QuotaGuard | None = None, post=None,
              api_key: str | None = None) -> LLMResult:
    """One JSON-mode chat call. Raises GroqError; never retries."""
    guard = guard or GUARD
    post = post or requests.post
    key = api_key or get_api_key()
    if not key:
        raise GroqError("no_key", "AI review isn't set up on this deployment (no Groq key found).")

    guard.preflight(estimate_tokens(messages))

    body = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0,
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "reasoning_effort": REASONING_EFFORT,
        "response_format": {"type": "json_object"},
    }
    try:
        resp = post(URL, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT_S)
    except requests.Timeout:
        raise GroqError("timeout", "The AI service took too long to answer. Please try again.") from None
    except requests.RequestException:
        raise GroqError("network", "Couldn't reach the AI service. Please try again.") from None

    quota = parse_quota(resp.headers)
    guard.record(quota)

    if resp.status_code == 429:
        wait = _retry_after(resp) or 60
        guard.block_for(wait)
        raise GroqError("rate_limited", f"The AI service is at its free-tier limit. "
                                        f"Please try again in about {int(wait)}s.", retry_after=wait)
    if resp.status_code in (401, 403):
        raise GroqError("auth", "The AI service rejected the key. Check the key in your secrets.")
    if resp.status_code == 404:
        raise GroqError("model", f"The AI model '{MODEL}' isn't available. It may have been retired.")
    if resp.status_code >= 400:
        try:
            detail = _short(resp.json().get("error", {}).get("message", ""))
        except Exception:
            detail = ""
        raise GroqError("http", f"The AI service returned an error ({resp.status_code}). {detail}".strip())

    try:
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
    except Exception:
        raise GroqError("bad_response", "The AI service sent a reply we couldn't read.") from None
    if not isinstance(content, str) or not content.strip():
        raise GroqError("bad_response", "The AI service sent an empty reply.")
    return LLMResult(content=content, model=data.get("model", MODEL),
                     usage=data.get("usage") or {}, quota=quota)

