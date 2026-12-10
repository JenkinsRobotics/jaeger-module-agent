"""Auto-load-on-intent: pick toolsets from the prompt before the first
model call (ported from JaegerAI's DomainToolsetRouter).

Scoping alone made the model spend a ``load_tools`` step to reach any
non-CORE tool, and Gemma 4 often skipped it (routing 100% -> 67.6%).
Here a few regexes read the owner's words and open the matching
:data:`TOOLSETS` up front, so the right schema is already there.

It only ever ADDS to the scoped view: CORE (with ``load_tools`` /
``describe_tool`` / ``list_tools``) stays, and a prompt that matches
nothing leaves the view exactly as scoping alone would. Routed groups
stick to the conversation (one ``JaegerAgent``), so "what about Tokyo?"
after a weather turn still sees ``get_weather`` and the schema prefix
only grows.

Opt-in: ``JAEGER_TOOLSET_SCOPING=route`` (scoping + routing). Plain
``=1`` is scoping without routing; unset/``0`` shows every tool.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from .toolset_scoping import TOOLSETS, _scoping_enabled

MAX_GROUPS = 2  # per turn, as JaegerAI: two small groups keep the view near 24 schemas


def routing_enabled() -> bool:
    return (_scoping_enabled()
            and os.environ.get("JAEGER_TOOLSET_SCOPING", "").strip().lower() == "route")


def applies(agent) -> bool:
    """Routing on, and this agent filters by visibility (an explicit
    ``tools=[...]`` list is the caller's choice, never widened)."""
    return (routing_enabled() and not getattr(agent, "_tools_filter_locked", True)
            and getattr(agent, "_tool_visibility", None) is not None)


def _rx(*alts: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(alts) + r")", re.IGNORECASE)


# toolset -> intent words. Order breaks ties (narrow before broad).
# Groups only a plugin fills (smart_home, bench) and the dev-only avatar
# are left out; the memory umbrella is CORE, so memory_granular is too.
ROUTES: dict[str, re.Pattern[str]] = {
    "web": _rx(r"weather", r"forecast", r"temperature", r"rain(?:ing)?\b", r"snow(?:ing)?\b",
               r"humid", r"umbrella"),
    "files": _rx(r"delete", r"get rid of", r"remove (?:the |a |that )?file", r"append", r"patch", r"director(?:y|ies)",
                 r"folders?\b", r"workspace", r"list (?:the |my |all )?files", r"rename", r"move (?:the |a |that )?file",
                 r"copy (?:the |a |that )?file", r"search (?:the |my )?(?:files|code)", r"grep", r"find in files"),
    "diagnostics": _rx(r"cpu", r"disk", r"ram\b", r"memory usage", r"uptime", r"system status",
                       r"self[- ]?check", r"health", r"diagnos", r"load average", r"battery"),
    "ocr": _rx(r"ocr", r"extract (?:the )?text", r"read the text", r"text (?:from|in) (?:an |the |this )?(?:image|pdf|screenshot|scan)", r"scanned"),
    "media": _rx(r"out loud", r"aloud", r"speak", r"say\b", r"read (?:it|this|that|.{1,40}) to me",
                 r"text[- ]to[- ]speech", r"tts\b", r"voice", r"listen", r"microphone", r"record (?:me|audio)",
                 r"image", r"picture", r"photo", r"draw", r"illustrat", r"video", r"what(?:'s| is) in (?:this|the) (?:image|picture|photo)"),
    "scheduling": _rx(r"schedul", r"cron", r"every (?:day|morning|evening|night|week|hour|monday|weekday)",
                      r"recurring", r"daily at", r"remind me (?:every|each)"),
    "code": _rx(r"terminal", r"shell", r"bash", r"zsh", r"command line", r"ssh (?:in)?to", r"pip install",
                r"install (?:a |the )?(?:package|library|dependency)", r"venv", r"virtualenv", r"pty"),
    "background": _rx(r"in the background", r"background (?:job|process|task)", r"long[- ]running",
                      r"open (?:the |this |that )?(?:url|link|website|app\b)", r"launch"),
    "skills": _rx(r"reload", r"skill registry", r"package (?:a |the |this )?skill", r"benchmark (?:a |the |this )?skill",
                  r"deep[- ]think", r"skill notes?", r"skill review", r"reflect"),
    "credentials": _rx(r"credentials?", r"passwords?\b", r"api[- ]?keys?", r"(?:api|access|auth) tokens?\b", r"secrets?\b"),
    "system_control": _rx(r"dark mode", r"light mode", r"volume", r"brightness", r"do[- ]not[- ]disturb", r"dnd\b",
                          r"prevent (?:the mac |it )?(?:from )?sleep", r"keep (?:the mac |it )?awake", r"mute", r"unmute"),
    "media_control": _rx(r"pause", r"resume (?:the )?music", r"next (?:song|track)", r"skip (?:this |the )?(?:song|track)",
                         r"song", r"music", r"spotify", r"now playing", r"what(?:'s| is) playing"),
    "calendar": _rx(r"calendar", r"appointments?\b", r"events?\b"),
    "reminders": _rx(r"reminders?\b", r"remind me"),
    "notes": _rx(r"notes app", r"apple notes", r"in (?:my )?notes\b", r"a note\b"),
    "contacts": _rx(r"contacts?\b", r"phone number", r"email address"),
    "email": _rx(r"e-?mails?\b", r"inbox", r"mail\b", r"unread"),
    "clipboard": _rx(r"clipboard", r"paste", r"copy (?:it|this|that) to"),
    "notifications": _rx(r"notif", r"alert me", r"pop ?up"),
    "shortcuts": _rx(r"shortcuts?\b"),
    "spotlight": _rx(r"spotlight", r"anywhere on (?:my|this|the) (?:mac|computer|disk)"),
    "computer_use": _rx(r"browser", r"click", r"web ?page", r"navigate to", r"screenshot", r"computer use",
                        r"fill (?:in|out) (?:the |a |this )?form"),
    "sessions": _rx(r"(?:past|previous|earlier|last|old) (?:conversations?|chats?|sessions?)", r"we talked about",
                    r"did we (?:discuss|talk)", r"conversation history"),
    "board": _rx(r"mark (?:it|that|this|.{1,30}) (?:as )?(?:done|complete)", r"move (?:it|that|the task|the card)",
                 r"(?:delete|remove|update|edit) (?:the |that |this )?(?:task|card)"),
    "people": _rx(r"my (?:friend|colleague|coworker|boss|wife|husband|partner|mom|dad|mother|father|brother|sister)",
                  r"(?:this|that) person", r"people (?:i|you) know"),
    "identity": _rx(r"your name", r"call yourself", r"rename yourself", r"your soul", r"your personality"),
    "models": _rx(r"(?:normal|high|deep[- ]sleep) mode", r"autonomy", r"(?:list|download|switch|which|what) (?:the )?models?\b",
                  r"model (?:files?|location)"),
    "plugins": _rx(r"plugins?\b", r"send (?:a |him |her |them )?(?:text|message)", r"telegram", r"slack", r"discord",
                   r"imessage", r"whatsapp"),
}


def route(prompt: str, *, max_groups: int = MAX_GROUPS) -> list[str]:
    """Up to ``max_groups`` toolset names for ``prompt``, best first.
    Score = distinct intent words hit; ties keep :data:`ROUTES` order."""
    scored = []
    for order, (name, rx) in enumerate(ROUTES.items()):
        hits = {m.group(0).lower() for m in rx.finditer(prompt or "")}
        if hits:
            scored.append((-len(hits), order, name))
    return [name for _, _, name in sorted(scored)[:max_groups]]


def deferred_note(visible: Iterable[str], available: Iterable[str]) -> str:
    """One short line naming the groups NOT in view, so the model knows
    they exist and how to reach them (JaegerAI's deferred-tools line)."""
    shown, have = set(visible), set(available)
    hidden = {ts: len((m & have) - shown) for ts, m in TOOLSETS.items()}
    hidden = {ts: n for ts, n in hidden.items() if n}
    if not hidden:
        return ""
    top = sorted(hidden, key=lambda ts: (-hidden[ts], ts))[:14]
    more = f", +{len(hidden) - len(top)} more" if len(hidden) > len(top) else ""
    return (f"Other tools are not loaded ({sum(hidden.values())}: "
            + ", ".join(f"{ts}({hidden[ts]})" for ts in top) + more
            + "); find one with list_tools(query) and bring it in with load_tools(<group>).")


__all__ = ["MAX_GROUPS", "ROUTES", "applies", "deferred_note", "route", "routing_enabled"]
