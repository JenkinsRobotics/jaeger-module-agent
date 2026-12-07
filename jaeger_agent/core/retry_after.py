"""Read how long a provider asked us to wait before retrying.

A rate-limited provider usually says when to come back: a ``Retry-After``
header, or a phrase in the error body ("try again in 6m0s", Gemini's
``retryDelay: "30s"``). Waiting that long beats guessing with backoff and
being refused again. Duck-typed like :mod:`jaeger_agent.core.errors`: no
SDK is imported.
"""

from __future__ import annotations

import re
import time
from email.utils import parsedate_to_datetime

# Longest wait we accept from a provider; callers may cap lower.
MAX_RETRY_AFTER_S = 30.0

_BODY_RE = re.compile(
    r"(?:retry|try again)[ _-]?(?:after|in|delay)\W{0,4}"
    r"((?:\d+(?:\.\d+)?\s?(?:ms|milliseconds?|h|m(?:in(?:ute)?s?)?|s(?:ec(?:ond)?s?)?)?)+)",
    re.IGNORECASE,
)
_PART_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(ms|milli|h|m|s)?", re.IGNORECASE)
_UNIT_S = {"ms": 0.001, "milli": 0.001, "h": 3600.0, "m": 60.0, "s": 1.0, "": 1.0}


def _from_headers(exc: BaseException) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is None:
        headers = getattr(exc, "headers", None)
    if not hasattr(headers, "get"):
        return None
    millis = headers.get("retry-after-ms") or headers.get("Retry-After-Ms")
    try:
        if millis is not None:
            return float(millis) / 1000.0
    except (TypeError, ValueError):
        pass
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return float(str(raw).strip())
    except ValueError:
        pass
    try:  # the header may instead be an HTTP date
        return parsedate_to_datetime(str(raw)).timestamp() - time.time()
    except (TypeError, ValueError):
        return None


def _from_body(exc: BaseException) -> float | None:
    match = _BODY_RE.search(f"{exc} {getattr(exc, 'body', '') or ''}")
    if not match:
        return None
    return sum(
        float(number) * _UNIT_S[unit.lower()]
        for number, unit in _PART_RE.findall(match.group(1))
    )


def retry_after_seconds(
    exc: BaseException, *, cap: float = MAX_RETRY_AFTER_S,
) -> float | None:
    """Seconds the provider asked for, within ``[0, cap]``; None if it did not say."""
    # ponytail: a wait longer than ``cap`` is shortened, not treated as
    # "give up and fail over"; add that if capped retries keep being refused.
    wait = _from_headers(exc)
    if wait is None:
        wait = _from_body(exc)
    if wait is None:
        return None
    return max(0.0, min(wait, cap))
