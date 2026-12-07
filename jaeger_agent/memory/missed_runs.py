"""Missed-run policy: what a schedule does when it is claimed late.

The Agent may be off, asleep or busy when a schedule comes due. A policy is
one short string, stored in ``schedules.missed_runs``:

  ``""`` / ``"run_once"``  fire once, late, then resume the normal rhythm.
                           The default, and what every schedule did before.
  ``"skip:<seconds>"``     drop an occurrence claimed more than that many
                           seconds late (1 to 86400); the next one is unaffected.
  ``"catch_up:<n>"``       recurring only: replay missed occurrences one
                           claim at a time, at most ``n`` (1 to 5) in a row,
                           then resume from now.
"""

from __future__ import annotations

from typing import Any

MAX_CATCH_UP = 5
_USAGE = ("Use run_once, skip:<1-86400 seconds late>, or, for a recurring "
          f"schedule, catch_up:<1-{MAX_CATCH_UP} runs>")


def normalize(value: Any, *, recurring: bool) -> str:
    """Validate a policy and return the string to store. Raises ``ValueError``."""
    text = str(value or "").strip().lower()
    if text in ("", "run_once"):
        return ""
    mode, _, number = text.partition(":")
    try:
        n = int(number)
    except ValueError:
        raise ValueError(_USAGE) from None
    if mode == "skip" and 1 <= n <= 86400:
        return f"skip:{n}"
    if mode == "catch_up" and recurring and 1 <= n <= MAX_CATCH_UP:
        return f"catch_up:{n}"
    raise ValueError(_USAGE)


def parse(stored: Any) -> tuple[str, int]:
    """Stored policy → ``(mode, number)``; anything unreadable is run_once."""
    mode, _, number = str(stored or "").partition(":")
    if mode in ("skip", "catch_up") and number.isdigit():
        return mode, int(number)
    return "run_once", 0


__all__ = ["MAX_CATCH_UP", "normalize", "parse"]
