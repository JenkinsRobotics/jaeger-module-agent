"""Turn convergence — stops a task finishing too early or stalling.

Ported from JaegerAI's ``TaskConvergenceController`` (dev-1.0.8), cut to
what Agent lacks. The backstop catches identical repeats and the verify
gate catches false "done" claims; neither notices that a turn edited
code and never ran it, skipped a file the user named, or keeps reading
without acting. Same soft contract as the gate: each warning or nudge
fires at most once per turn, and a turn that edited no code and named
no file never sees a finish nudge.

Stall warnings ride on the tool result (like ``loop_warning``); finish
nudges go through the verify-gate slot in ``turn.py``.
"""

from __future__ import annotations

import os
import re
from typing import Any

_EDIT_TOOLS = frozenset({"write_file", "append_file", "patch"})
_FILE_TOOLS = _EDIT_TOOLS | {"copy_file", "move_file"}
_RUN_TOOLS = frozenset({"terminal", "execute_code", "run_in_venv",
                        "remote_terminal", "pty"})
_CODE_EXT = (".py", ".js", ".jsx", ".ts", ".tsx", ".rs", ".go", ".c",
             ".cpp", ".h", ".java", ".swift", ".rb", ".sh")

# A file the prompt asks to be made: "create notes.txt", "write a file
# called x.py", "save the result to math.txt". A creation verb must own
# the name directly or through called/named/to/into/as/at, so "read
# notes.txt" or "write a function that parses data.csv" asks for nothing.
_FILLER = r"(?:(?:a|an|the|new|file|at)\s+)*"
_NAME = r"[\w~/.-]*\w\.(?:py|json|txt|md|csv|ya?ml|toml|sh|js|ts|html)\b"
_ARTIFACT_RE = re.compile(
    rf"\b(?:write|create|save|make|generate|produce|output)\s+"
    rf"(?:{_FILLER}(?P<a>{_NAME})"
    rf"|[^.?!\n]{{0,60}}?\b(?:called|named|to|into|as|at)\s+{_FILLER}(?P<b>{_NAME}))",
    re.IGNORECASE,
)

# Status-checking shell commands, locally or over ssh. Search commands
# (grep/find) are exploration, not polling, so they stay out.
_POLL_RE = re.compile(
    r"^\s*(?:ssh\s+\S+\s+['\"]?\s*)?"
    r"(?:ls|ps|pgrep|pidof|cat|tail|head|stat|test|sleep|df|du|uptime|wc)\b",
    re.IGNORECASE,
)
_SHELL_TOOLS = frozenset({"terminal", "remote_terminal"})

READ_STALL = 8         # read-only calls in a row before "act or answer"
UNTESTED_EDITS = 3     # code edits without a run before "test now"
SHELL_FAILURES = 3     # failed commands in a row before "read the error"
WARN_POLLS = 3         # status-check commands in a row before a warning
MAX_POLLS = 5          # ...and before the turn halts


def requested_files(prompt: str) -> list[str]:
    """Basenames of the files a prompt explicitly asks to be produced."""
    out: list[str] = []
    for m in _ARTIFACT_RE.finditer(prompt or ""):
        name = os.path.basename(m.group("a") or m.group("b"))
        if name and name not in out:
            out.append(name)
    return out[:8]


class TurnConvergence:
    """Per-turn counters. Fresh instance per turn; never raises."""

    def __init__(self, prompt: str = "") -> None:
        self.wanted = requested_files(prompt)
        self.made: set[str] = set()       # basenames touched this turn
        self.untested: list[str] = []     # code edited since the last run
        self.edits = self.reads = self.fails = self.polls = 0
        self.fired: set[str] = set()

    def _once(self, key: str, text: str) -> str | None:
        if key in self.fired:
            return None
        self.fired.add(key)
        return text

    def record(self, name: str, args: Any, ok: bool,
               is_read: bool = False) -> str | None:
        """Note one finished call; return in-band guidance or ``None``."""
        args = args if isinstance(args, dict) else {}
        if name in _RUN_TOOLS:
            # a shell command may create a requested file ("echo > x.txt")
            cmd = str(args.get("command") or args.get("code") or "")
            # Polling: varied status checks dodge the identical-args
            # backstop. After an edit, cat/ls is checking the work.
            if ok and name in _SHELL_TOOLS and _POLL_RE.search(cmd) and not self.untested:
                self.polls += 1
                if self.polls >= WARN_POLLS:
                    return self._once("polls", (
                        f"[convergence warning: {self.polls} status-check "
                        f"commands in a row; at {MAX_POLLS} the turn halts. "
                        "Stop polling. If a long job is running, leave it in "
                        "the background and answer the user now — "
                        "pending_background reports when it finishes.]"))
                return None
            self.polls = 0 if ok else self.polls
            self.untested, self.edits, self.reads = [], 0, 0
            self.made.update(w for w in self.wanted if w in cmd)
            self.fails = 0 if ok else self.fails + 1
            if self.fails >= SHELL_FAILURES:
                return self._once("fails", (
                    f"[convergence warning: {self.fails} commands failed in "
                    "a row. Stop retrying variations — read the exact error "
                    "above and inspect the failing file before the next run.]"))
            return None
        if is_read:
            self.reads += 1
            if self.reads >= READ_STALL and not self.untested:
                return self._once("reads", (
                    f"[convergence warning: {self.reads} read-only calls in a "
                    "row without acting. Either take the action now or answer "
                    "from what you have already found.]"))
            return None
        if not ok:
            return None
        self.reads = self.polls = 0
        if name in _FILE_TOOLS:
            for key in ("path", "dst"):
                if args.get(key):
                    self.made.add(os.path.basename(str(args[key])))
        path = str(args.get("path") or "")
        if name in _EDIT_TOOLS and path.lower().endswith(_CODE_EXT):
            self.edits += 1
            if path not in self.untested:
                self.untested.append(path)
            if self.edits >= UNTESTED_EDITS:
                return self._once("edits", (
                    f"[convergence warning: {self.edits} code edits without "
                    "running anything. Stop editing and run the narrowest "
                    "test or the code itself now.]"))
        return None

    def halt_reason(self) -> str | None:
        if self.polls >= MAX_POLLS:
            return f"ran {self.polls} status-check commands in a row without acting"
        return None

    def finish_nudge(self, tool_names: Any = ()) -> str | None:
        """Nudge for a candidate final answer, or ``None`` to accept it.
        Named-but-missing files outrank untested code, which is only
        nudged when the agent has a tool that can run it."""
        missing = [w for w in self.wanted if w not in self.made]
        if missing:
            nudge = self._once("artifact", (
                f"SYSTEM NUDGE: The request asked for {', '.join(missing)}, "
                "but no tool created it this turn. Create it NOW with the "
                "right tool — or state plainly that it was NOT created."))
            if nudge:
                return nudge
        if self.untested and _RUN_TOOLS & set(tool_names):
            return self._once("verify", (
                f"SYSTEM NUDGE: You changed code ({', '.join(self.untested[-3:])}) "
                "and have not run it since. Run it or its targeted test NOW "
                "to confirm it works, then give your final answer."))
        return None


__all__ = ["TurnConvergence", "requested_files"]
