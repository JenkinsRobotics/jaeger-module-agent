"""Repair tool arguments against the tool's own schema before validation.

Local models drift on argument NAMES and SHAPES more than on JSON syntax
(that is :func:`jaeger_agent.dialects.repair_arguments`). Every fix here
only maps onto a parameter the tool actually declares, and only when the
model left that parameter out, so a correct call is never rewritten.
"""
from __future__ import annotations

import difflib
import json
from typing import Any

# Declared name -> names models use for it instead.
_ALIASES: dict[str, tuple[str, ...]] = {
    "path": ("file_path", "filepath", "filename", "file"),
    "query": ("q", "search_query", "search", "term", "keywords", "keyword"),
    "command": ("cmd", "shell_command", "script"),
    "code": ("source", "python", "script"),
    "content": ("contents", "text", "body", "data"),
    "old": ("old_string", "old_text", "target", "find", "search"),
    "new": ("new_string", "new_text", "replacement", "replace"),
    "target": ("old_string", "old_text", "find"),
    "replacement": ("new_string", "new_text", "replace"),
    "url": ("uri", "link", "href"),
    "src": ("source", "from", "from_path"),
    "dst": ("destination", "dest", "to", "to_path"),
    "expression": ("expr", "formula", "math"),
    "location": ("city", "place", "loc"),
}
# Keys a model wraps the real arguments in.
_WRAPPERS = ("arguments", "parameters", "params", "input", "kwargs", "args")
# Keys a model puts a lone positional value under.
_LONE = ("value", "text", "input", "arg", "argument")


def _accepts(prop: Any, kind: str) -> bool:
    if not isinstance(prop, dict):
        return False
    types = [prop.get("type")] + [v.get("type") for v in prop.get("anyOf") or [] if isinstance(v, dict)]
    return kind in types


def repair_tool_args(args: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Return ``args`` with wrapper/alias/lone-value/stringify drift fixed."""
    props = schema.get("properties") or {}
    if not isinstance(args, dict) or not props:
        return args
    out = dict(args)
    # {"arguments": {...}} and friends, at most two levels deep.
    for _ in range(2):
        if len(out) != 1:
            break
        key, val = next(iter(out.items()))
        if key not in _WRAPPERS or key in props:
            break
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except ValueError:
                break
        if not isinstance(val, dict):
            break
        out = dict(val)
    for name, aliases in _ALIASES.items():
        if name in props and name not in out:
            for alias in aliases:
                if alias in out and alias not in props:
                    out[name] = out.pop(alias)
                    break
    # {"value": "x"} for a tool with one required parameter.
    if len(out) == 1:
        key = next(iter(out))
        required = [r for r in schema.get("required") or [] if r in props]
        if key in _LONE and key not in props:
            slot = required[0] if len(required) == 1 else (next(iter(props)) if len(props) == 1 else None)
            if slot is not None:
                out[slot] = out.pop(key)
    # A structured value where the tool wants a string: send its JSON.
    for key, val in out.items():
        if isinstance(val, (dict, list)) and _accepts(props.get(key), "string") \
                and not _accepts(props.get(key), "object") and not _accepts(props.get(key), "array"):
            out[key] = json.dumps(val, ensure_ascii=False)
    return out


def missing_args_error(name: str, args: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any] | None:
    """A tool result naming the missing required arguments, or ``None``.

    Says what is missing and what is accepted, which a model can act on;
    a raw pydantic ValidationError mostly gets the same call retried."""
    props = schema.get("properties") or {}
    missing = [r for r in schema.get("required") or [] if r not in args]
    if not missing:
        return None
    return {
        "ok": False,
        "error": (
            f"missing required argument(s) for {name}: {', '.join(missing)}. "
            f"Accepted arguments: {', '.join(props) or '(none)'}."
        ),
        "error_type": "invalid_arguments",
        "retryable": True,
    }


def unknown_tool_error(name: str, known: list[str]) -> dict[str, Any]:
    """The unknown-tool result, with the closest registered names."""
    close = difflib.get_close_matches(name, known, n=3, cutoff=0.6)
    hint = f" Did you mean one of: {', '.join(close)}?" if close else ""
    return {
        "ok": False,
        "error": f"unknown tool {name!r}.{hint}",
        "error_type": "unknown_tool",
        "retryable": False,
    }
