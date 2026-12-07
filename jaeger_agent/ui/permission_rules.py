"""Standing "Always allow" rules for desktop approvals, kept across restarts.

A rule is one tool plus an argument pattern (`shell.run_shell:git`, `email.send_email:*`), stored in
`<state dir>/permission_rules.json`. `Approvals` asks here before it asks the owner. Nothing here can
widen the host policy: a rule only answers a prompt the desktop would otherwise have shown.

Fails closed. A catastrophic or secret-touching call, a compound shell command, a shell wrapper,
interpreter or deleting program, an unreadable rules file: none of them match, so the owner is asked as before.

Ported from Jaeger AI's `jaeger_gateway.permissions`, with the Agent's tool names and a stricter shell
pattern (the source matched on the first word of a chained command).
"""
import json
import re
import shlex
import threading
import time
import uuid
from pathlib import Path

from jaeger_os.core.safety.command_guard import check_hardline

FILE = "permission_rules.json"
LIMIT = 100
SHELL = "shell.run_shell"

# Never pre-approved, whatever rule exists.
_CATASTROPHIC = re.compile(
    r"(?:^|[;&|\n]\s*)(?:sudo\s+)?"
    r"(?:"
    r"rm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(?:/|/\*|~|~/\*|\$HOME|\$HOME/\*|/Users|/System|/Library|/Applications)(?:\s|$)"
    r"|(?:mkfs|wipefs|fdisk|diskutil\s+eraseDisk|dd\s+.*of=/dev/|shutdown|reboot|halt)\b"
    r"|curl\b[^|]*\|\s*(?:env\s+)?(?:sh|bash|zsh)\b"
    r"|wget\b[^|]*\|\s*(?:env\s+)?(?:sh|bash|zsh)\b"
    r")",
    re.IGNORECASE,
)
_SECRETS = re.compile(
    r"\.ssh/|\.aws/|\.gnupg/|\.kube/|\.netrc|\.jaeger/|credentials/|secrets\.env|" + re.escape(FILE),
    re.IGNORECASE,
)
# Each remote task is a different person's instruction: approving one says nothing about the next.
# Leaving the shell sandbox is asked for every time.
_NO_STANDING_RULE = frozenset({"messaging.remote_task", "shell.run_shell_unsandboxed"})
# A rule for one of these would be a rule for any command at all, or for deleting and overwriting at will.
_WRAPPERS = frozenset(
    "sudo doas su sh bash zsh ksh dash fish env xargs eval exec nohup nice time command builtin "
    "python python3 node perl ruby osascript ssh "
    "rm rmdir mv dd find chmod chown kill killall pkill launchctl diskutil".split()
)
_COMPOUND = re.compile(r"[;&|<>\n\r`]|\$\(")
_VERB = re.compile(r"[A-Za-z0-9._+/-]{1,80}")


def call(request):
    """(tool, arguments) for a permission request. Argument-aware tools carry their arguments as JSON."""
    try:
        args = json.loads(request.summary or "")
    except ValueError:
        args = None
    return f"{request.skill}.{request.operation}", args if isinstance(args, dict) else {}


def catastrophic(request):
    tool, args = call(request)
    text = request.summary or ""
    if tool == SHELL:
        command = str(args.get("command") or "")
        if not command or _CATASTROPHIC.search(command) or check_hardline(command):
            return True
    return bool(_SECRETS.search(text))


def _shell_verb(command):
    """The program a single plain command runs, or "" when one word cannot stand for the whole command."""
    if _COMPOUND.search(command):
        return ""
    try:
        words = shlex.split(command)
    except ValueError:
        return ""
    verb = words[0] if words else ""
    # A bare name only: `/tmp/x/git` is not `git`, and `A=b git` changes what `git` does.
    if "=" in verb or not _VERB.fullmatch(verb) or verb.rsplit("/", 1)[-1] in _WRAPPERS:
        return ""
    return verb


def pattern(request):
    """(pattern, label) for the rule this request could become, or None when it may only be approved once."""
    tool, args = call(request)
    if tool in _NO_STANDING_RULE or catastrophic(request):
        return None
    if tool == SHELL:
        verb = _shell_verb(str(args.get("command") or ""))
        return (f"{tool}:{verb}", f"{verb} commands in the terminal") if verb else None
    # ponytail: other tools get one rule per tool. Add a per-recipient / per-host pattern here when a tool
    # that reaches Approvals passes its arguments (today only run_shell and download_model do).
    return f"{tool}:*", f"{request.skill} · {request.operation}"


class PermissionRules:
    def __init__(self, state_dir):
        self.path = Path(state_dir) / FILE
        self.lock = threading.RLock()

    def _load(self):
        try:
            rules = json.loads(self.path.read_text(encoding="utf-8"))["rules"]
            return [r for r in rules if isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k] for k in ("id", "pattern"))]
        except (OSError, ValueError, KeyError, TypeError):
            return []                                    # missing or damaged: no standing rules

    def _save(self, rules):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"version": 1, "rules": rules}, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def listing(self):
        with self.lock:
            return self._load()

    def add(self, request):
        found = pattern(request)
        if found is None:
            raise ValueError("This action can only be approved one at a time")
        with self.lock:
            rules = self._load()
            for rule in rules:
                if rule["pattern"] == found[0]:
                    return rule
            if len(rules) >= LIMIT:
                raise ValueError("Too many standing rules; revoke one first")
            rule = {"id": uuid.uuid4().hex[:12], "tool": call(request)[0], "pattern": found[0],
                    "label": found[1], "created_at": time.time()}
            self._save(rules + [rule])
            return rule

    def revoke(self, ident):
        with self.lock:
            rules = self._load()
            kept = [r for r in rules if r["id"] != ident]
            if len(kept) == len(rules):
                return False
            self._save(kept)
            return True

    def matches(self, request):
        """The rule that pre-approves this request, or None."""
        found = pattern(request)
        if found is None:
            return None
        return next((r for r in self.listing() if r["pattern"] == found[0]), None)
