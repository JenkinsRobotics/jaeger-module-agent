"""Last-chance recovery of tool calls written as plain text.

Runs only when the adapter found no call. Shapes no dialect claims but
local models still emit: a ``<tool_call>`` that never closes,
``[call: name(args)]``, ``{"name_of_tool": {...}}`` and
``<name_of_tool arg="..."/>``. A call is recovered only when its name is
a registered tool, so prose that merely looks like one stays prose.
"""

from __future__ import annotations

import json
import re
from html import unescape
from typing import Any, Iterable

from . import _shared

_OPEN = re.compile(r"<tool_call>")
_BRACKET = re.compile(r"\[(?:call|tool):\s*([\w.-]+)\s*\((.*?)\)\]", re.DOTALL | re.IGNORECASE)
_FENCED = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_TAG = re.compile(r"<([A-Za-z_][\w-]*)((?:\s+[A-Za-z_][\w-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'))+)\s*/?>")
_ATTR = re.compile(r"([A-Za-z_][\w-]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def _unclosed(text: str) -> Iterable[tuple[str | None, Any, tuple[int, int]]]:
    opens = list(_OPEN.finditer(text))
    if not opens or "</tool_call>" in text[opens[-1].end():]:
        return
    start = opens[-1].end()
    brace = text.find("{", start)
    if brace < 0 or text[start:brace].strip(" \n`json"):
        return
    body = _shared.degemma_quotes(text[brace:])
    try:  # the JSON must be whole: a cut-off call is not a call
        _, end = json.JSONDecoder(strict=False).raw_decode(body)
    except ValueError:
        return
    call = _shared.payload_to_call(body[:end])
    if call:
        yield call["name"], call["args"], (opens[-1].start(), len(text))


def _bracket(text: str) -> Iterable[tuple[str | None, Any, tuple[int, int]]]:
    for m in _BRACKET.finditer(text):
        body = m.group(2).strip()
        args = _shared.parse_drift_payload(body) if body.startswith("{") else _shared.parse_paren_args(body)
        yield m.group(1), args or {}, m.span()


def _single_key(text: str) -> Iterable[tuple[str | None, Any, tuple[int, int]]]:
    stripped = text.strip()
    spans = [(m.group(1), m.span()) for m in _FENCED.finditer(text)]
    if stripped.startswith("{"):
        spans.append((stripped, (0, len(text))))
    for blob, span in spans:
        try:
            obj = json.loads(blob, strict=False)
        except ValueError:
            continue
        if isinstance(obj, dict) and len(obj) == 1:
            name, args = next(iter(obj.items()))
            if isinstance(args, dict):
                yield name, args, span


def _tags(text: str) -> Iterable[tuple[str | None, Any, tuple[int, int]]]:
    for m in _TAG.finditer(text):
        args = {a.group(1): unescape(a.group(2) if a.group(2) is not None else a.group(3))
                for a in _ATTR.finditer(m.group(2))}
        yield m.group(1), args, m.span()


def recover_tool_calls(text: str, known: frozenset[str]) -> tuple[list[dict[str, Any]], str]:
    """Return ``(tool_calls, text_without_them)``; ``([], text)`` when none."""
    if not text or not known:
        return [], text
    for shape in (_unclosed, _bracket, _single_key, _tags):
        found = []
        for name, args, span in shape(text):
            name = _shared.normalize_tool_name(str(name or ""), known)
            if name in known and isinstance(args, dict):
                found.append((name, args, span))
        if found:
            calls = [{"id": _shared.new_id("drift"), "name": n, "arguments": a} for n, a, _ in found]
            for _, _, (s, e) in sorted(found, key=lambda f: f[2], reverse=True):
                text = text[:s] + text[e:]
            return calls, text.strip()
    return [], text
