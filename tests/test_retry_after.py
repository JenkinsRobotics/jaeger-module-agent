"""A provider's Retry-After decides the retry wait, within a cap."""

from __future__ import annotations

from email.utils import formatdate
from types import SimpleNamespace
import time

import pytest

from jaeger_agent.core import errors
from jaeger_agent.core.retry_after import retry_after_seconds
from jaeger_agent.loop.support import _retry_delay


class RateLimitError(Exception):
    status_code = 429

    def __init__(self, message="slow down", headers=None, body=None):
        super().__init__(message)
        self.response = SimpleNamespace(status_code=429, headers=headers or {})
        self.body = body


def test_header_forms():
    assert retry_after_seconds(RateLimitError(headers={"retry-after": "7"})) == 7.0
    assert retry_after_seconds(RateLimitError(headers={"Retry-After": "1.5"})) == 1.5
    assert retry_after_seconds(RateLimitError(headers={"retry-after-ms": "250"})) == 0.25
    date = formatdate(time.time() + 10, usegmt=True)
    assert 8 <= retry_after_seconds(RateLimitError(headers={"retry-after": date})) <= 10


@pytest.mark.parametrize("message, seconds", [
    ("Rate limit reached. Please try again in 1.5s.", 1.5),
    ("Please try again in 20ms", 0.02),
    ("try again in 0m12s", 12.0),
    ("Please retry after 9 seconds", 9.0),
    ("quota hit {'retryDelay': '4s'}", 4.0),
])
def test_body_forms(message, seconds):
    assert retry_after_seconds(RateLimitError(message)) == pytest.approx(seconds)


def test_body_dict_is_read():
    exc = RateLimitError(body={"error": {"message": "retry after 3s"}})
    assert retry_after_seconds(exc) == 3.0


def test_capped_floored_and_absent():
    assert retry_after_seconds(RateLimitError(headers={"retry-after": "3600"})) == 30.0
    assert retry_after_seconds(RateLimitError("try again in 6m0s")) == 30.0
    assert retry_after_seconds(RateLimitError(headers={"retry-after": "-5"})) == 0.0
    assert retry_after_seconds(RateLimitError(headers={"retry-after": "soon"})) is None
    assert retry_after_seconds(ValueError("boom")) is None


def test_loop_delay_honours_retry_after_and_keeps_backoff_without_it():
    assert _retry_delay("rate_limit", 1, RateLimitError(headers={"retry-after": "12"})) == 12.0
    assert 2.0 <= _retry_delay("rate_limit", 1, RateLimitError()) <= 3.0
    assert 2.0 <= _retry_delay("rate_limit", 1) <= 3.0


def test_retry_call_sleeps_what_the_provider_asked(monkeypatch):
    slept = []
    monkeypatch.setattr(errors.time, "sleep", slept.append)
    calls = iter([RateLimitError(headers={"retry-after": "4"}),
                  RateLimitError(headers={"retry-after": "500"}), "ok"])

    def fn():
        item = next(calls)
        if isinstance(item, Exception):
            raise item
        return item

    assert errors.retry_call(fn, attempts=3, max_delay=20.0) == "ok"
    assert slept == [4.0, 20.0]
