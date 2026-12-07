"""Reminders, Notes and Mail reading: every osascript call goes to a stub runner.

Nothing here talks to the real apps. The stub captures the command so the
tests can assert what WOULD have run."""
import json
import multiprocessing
import subprocess
import time
import types
from pathlib import Path

import pytest
from jaeger_os.core.tools.tool_registry import get_tool

from jaeger_agent.tools import mail, notes, reminders
from jaeger_agent.util import appleevents

FS, RS = appleevents.FIELD_SEP, appleevents.ROW_SEP


@pytest.fixture(autouse=True)
def stub_macos(monkeypatch, tmp_path):
    """Pretend to be a Mac with osascript, lock under tmp, and make an
    unstubbed call fail loudly instead of reaching a real app."""
    monkeypatch.setattr(appleevents.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(appleevents.shutil, "which", lambda _x: "/usr/bin/osascript")
    monkeypatch.setenv("JAEGER_APPLEEVENTS_LOCK_DIR", str(tmp_path / "locks"))

    def refuse(*_a, **_k):
        raise AssertionError("test reached real osascript")
    monkeypatch.setattr(appleevents.subprocess, "run", refuse)


class Runner:
    def __init__(self, stdout="", returncode=0, stderr=""):
        self.reply = types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        self.cmd = None

    def __call__(self, cmd, **_kwargs):
        self.cmd = cmd
        return self.reply

    @property
    def script(self):
        return self.cmd[self.cmd.index("-e") + 1]


def test_reminders_list_create_complete():
    run = Runner(f"Shop{FS}r1{FS}Order servos{FS}false{FS}{RS}Home{FS}r2{FS}Bins{FS}true{FS}2026-12-07T09:00:00")
    out = reminders.list_reminders(list_name='Sh"op', limit=500, runner=run)
    assert out["listed"] and out["count"] == 2
    assert out["reminders"][0] == {"list": "Shop", "id": "r1", "title": "Order servos",
                                   "completed": False, "due": ""}
    assert out["reminders"][1]["completed"] and out["reminders"][1]["due"].startswith("2026-12-07")
    assert 'list "Sh\\"op"' in run.script and ">= 100" in run.script   # escaped, limit clamped
    assert "whose completed is false" in run.script

    run = Runner(f"Shop{FS}r3")
    made = reminders.create_reminder("Test motor", due="2026-02-28T14:30", notes="bench", runner=run)
    assert made == {"created": True, "title": "Test motor", "list": "Shop", "id": "r3",
                    "due": "2026-02-28T14:30:00"}
    script = run.script
    assert "set month of dueDate to 2" in script and f"set time of dueDate to {14 * 3600 + 30 * 60}" in script
    assert script.index("set day of dueDate to 1\n") < script.index("set month of dueDate")
    assert 'body:"bench"' in script and "default list" in script

    done = reminders.complete_reminder("Test motor", runner=Runner(f"completed{FS}Shop"))
    assert done == {"completed": True, "title": "Test motor", "list": "Shop"}
    assert not reminders.complete_reminder("Nope", runner=Runner("not_found"))["completed"]


def test_bad_input_never_reaches_osascript():
    run = Runner()
    assert "error" in reminders.create_reminder("  ", runner=run)
    assert "could not parse due" in reminders.create_reminder("x", due="next week", runner=run)["error"]
    assert "error" in reminders.complete_reminder("", runner=run)
    assert "error" in notes.read_note("", runner=run)
    assert "error" in notes.create_note("t", "x" * 20_001, runner=run)
    assert "error" in mail.list_mail("", runner=run)
    assert "integer" in mail.read_mail("iCloud", "1; delete", runner=run)["error"]
    assert run.cmd is None


def test_notes_search_read_create():
    page = {"notes": [{"id": "n1", "title": "JP01 BOM", "folder": "Robotics",
                       "modified": "2026-11-27T10:00:00.000Z"}], "total": 3}
    run = Runner(json.dumps(page))
    found = notes.search_notes('B"OM', folder="Robotics", limit=1, runner=run)
    assert found["listed"] and found["total"] == 3 and found["notes"][0]["title"] == "JP01 BOM"
    # JavaScript, with the query passed as an argument rather than spliced into source
    assert run.cmd[:3] == ["osascript", "-l", "JavaScript"]
    assert run.cmd[-3:] == ["Robotics", 'B"OM', "1"] and 'B"OM' not in run.script
    assert not notes.search_notes(runner=Runner("not json"))["listed"]

    rd = notes.read_note("JP01 BOM", runner=Runner(
        f"Robotics{FS}n1{FS}<h1>JP01 BOM</h1><div>Servo x4 &amp; horn</div>"))
    assert rd["read"] and rd["folder"] == "Robotics" and "Servo x4 & horn" in rd["content"]
    assert "<" not in rd["content"] and not rd["truncated"]
    assert "no note titled" in notes.read_note("Missing", runner=Runner(""))["error"]

    run = Runner(f"Notes{FS}n2")
    made = notes.create_note('Spec "A"', "Line 1\n<b>Line 2</b>", runner=run)
    assert made == {"created": True, "title": 'Spec "A"', "folder": "Notes", "id": "n2"}
    assert "Line 1<br>&lt;b&gt;Line 2&lt;/b&gt;" in run.script      # body is escaped, not HTML
    assert "Spec &quot;A&quot;" in run.script


def test_mail_list_search_read_without_marking_read():
    run = Runner(f"iCloud{FS}INBOX{FS}Archive{RS}Work{FS}INBOX{RS}")
    boxes = mail.list_mailboxes(runner=run)
    assert boxes["accounts"] == [{"account": "iCloud", "mailboxes": ["INBOX", "Archive"]},
                                 {"account": "Work", "mailboxes": ["INBOX"]}]

    run = Runner(f"41{FS}false{FS}Sam <sam@example.com>{FS}Deck | v2{FS}Friday{RS}"
                 f"40{FS}true{FS}Ann{FS}Lunch{FS}Thursday{RS}")
    listed = mail.list_mail("iCloud", "Lists/Robots", query='de"ck', unread_only=True, runner=run)
    assert listed["count"] == 2
    assert listed["messages"][0] == {"id": "41", "read": False, "sender": "Sam <sam@example.com>",
                                     "subject": "Deck | v2", "date": "Friday"}
    script = run.script
    assert 'mailbox "Robots" of mailbox "Lists" of account "iCloud"' in script
    assert 'read status is false and (subject contains "de\\"ck" or sender contains "de\\"ck")' in script
    plain = Runner("")
    assert mail.list_mail("iCloud", runner=plain)["messages"] == []
    assert "messages 1 thru n of src" in plain.script

    run = Runner(f"Sam{FS}Deck{FS}Friday{FS}false{FS}Hi,\nsee attached{FS}still body")
    msg = mail.read_mail("iCloud", 41, runner=run)
    assert msg["read"] and msg["was_read"] is False and msg["subject"] == "Deck"
    assert msg["content"] == f"Hi,\nsee attached{FS}still body"
    assert "whose id is 41" in run.script

    # No mail script may set a flag, move, delete or send. The one
    # assignment allowed puts the read flag BACK to what it was.
    for script in (script, plain.script, run.script):
        writes = [ln.strip() for ln in script.splitlines()
                  if "read status of m to" in ln or any(
                      verb in ln for verb in ("delete ", "move ", "send ", "make new"))]
        assert writes in ([], ["if (read status of m) is not wasRead then set read status of m to wasRead"])


def test_failures_come_back_as_errors():
    denied = Runner(returncode=1, stderr="Not authorized to send Apple events to Reminders. (-1743)")
    assert "-1743" in reminders.list_reminders(runner=denied)["error"]

    def timeout(cmd, **_k):
        raise subprocess.TimeoutExpired(cmd, 20)
    err = notes.read_note("x", runner=timeout)["error"]
    assert "timed out" in err and "Privacy & Security > Automation" in err


def test_not_macos(monkeypatch):
    monkeypatch.setattr(appleevents.platform, "system", lambda: "Linux")
    run = Runner()
    assert "only available on macOS" in mail.list_mailboxes(runner=run)["error"]
    assert "only available on macOS" in reminders.create_reminder("x", runner=run)["error"]
    assert run.cmd is None


def test_each_action_passes_its_own_gate():
    """One tool per app, but the gate is per action: reading never asks,
    and a change asks at the tier create_event and send_email ask at."""
    from jaeger_agent.skill_registry.toolset_scoping import TOOLSETS
    from jaeger_os.core.safety.permissions import PermissionDenied, PermissionPolicy, use_policy

    reads = [("reminders", {"action": "list"}),
             ("notes", {"action": "search", "title": "bom"}),
             ("notes", {"action": "read", "title": "t"}),
             ("mail", {"action": "mailboxes"}),
             ("mail", {"action": "list", "account": "a", "unread_only": True}),
             ("mail", {"action": "read", "account": "a", "message_id": 1})]
    writes = [("reminders", {"action": "create", "title": "Call Sam", "due": "2026-07-16"}, "create_reminder"),
              ("reminders", {"action": "complete", "title": "Call Sam"}, "complete_reminder"),
              ("notes", {"action": "create", "title": "Spec", "body": "b"}, "create_note"),
              # the two existing tools whose approval tier the new ones must match
              ("create_event", {"title": "t", "start": "2026-01-01", "end": "2026-01-02"}, "create_event"),
              ("send_email", {"to": "a@example.com", "subject": "s", "body": "b"}, "send_email")]
    classified = set().union(*TOOLSETS.values())
    assert {"reminders", "notes", "mail"} <= classified
    assert get_tool("mail").side_effect == "read"                       # usable when tools are read-only
    assert get_tool("reminders").permission_tier == get_tool("notes").permission_tier == "EXTERNAL_EFFECT"
    asked = []

    class Deny:
        def confirm(self, request):
            asked.append((request.operation, request.tier.name, request.summary))
            return False

    with use_policy(PermissionPolicy(confirmation=Deny())):
        for name, args, _ in writes:
            with pytest.raises(PermissionDenied):        # refused before any script is built
                get_tool(name).dispatch(args)
        assert [(op, tier) for op, tier, _ in asked] == [(op, "EXTERNAL_EFFECT") for _, _, op in writes]
        assert json.loads(asked[0][2]) == {"title": "Call Sam", "list_name": "", "due": "2026-07-16"}
        for name, args in reads:
            # Not asked: it ran, and got as far as the (stubbed) osascript call.
            assert "test reached real osascript" in get_tool(name).dispatch(args)["error"]
        assert len(asked) == len(writes)
        for name in ("reminders", "notes", "mail"):
            assert "unknown action" in get_tool(name).dispatch({"action": "delete"})["error"]


def _hold_lock(lock_dir, log_file, worker):
    import os
    os.environ["JAEGER_APPLEEVENTS_LOCK_DIR"] = lock_dir
    from jaeger_agent.util.appleevents import appleevents_lock
    with appleevents_lock("mail"):
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(f"enter:{worker}\n")
        time.sleep(0.12)
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(f"exit:{worker}\n")


def test_lock_serialises_separate_processes(tmp_path: Path):
    log = tmp_path / "events.log"
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_hold_lock, args=(str(tmp_path / "locks"), str(log), w))
             for w in ("p1", "p2")]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=20)
        assert p.exitcode == 0
    lines = log.read_text(encoding="utf-8").splitlines()
    first, second = lines[0].split(":")[1], lines[2].split(":")[1]
    assert lines == [f"enter:{first}", f"exit:{first}", f"enter:{second}", f"exit:{second}"]
