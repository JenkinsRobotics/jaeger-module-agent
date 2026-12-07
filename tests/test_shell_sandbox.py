"""The shell sandbox: off by default, really confining when on, refusing when it cannot confine."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from jaeger_os.core.safety.permissions import PermissionDenied, PermissionPolicy, PermissionTier, use_policy

from jaeger_agent.core.config import AgentConfig
from jaeger_agent.tools import code
from jaeger_agent.ui.permissions import tool_policy
from jaeger_agent.util import shell_sandbox

seatbelt = pytest.mark.skipif(sys.platform != "darwin" or not shell_sandbox.SEATBELT.is_file(), reason="needs macOS sandbox-exec")


class Asked:
    """Stands in for the desktop prompt: records each request and answers it."""
    def __init__(self, answer=True):
        self.requests, self.answer = [], answer

    def confirm(self, request):
        self.requests.append(request)
        return self.answer


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A bound workspace, the sandbox setting on, and a desktop that approves what it is asked."""
    layout = SimpleNamespace(skills_dir=tmp_path / "state" / "skills", workspace_dir=tmp_path / "state" / "workspace",
                             credentials_dir=tmp_path / "state" / "credentials")
    for directory in vars(layout).values():
        directory.mkdir(parents=True)
    (layout.credentials_dir / "token").write_text("private")
    monkeypatch.setattr(code, "_require_layout", lambda: layout)
    monkeypatch.setattr(code, "_audit", lambda *a, **k: None)
    monkeypatch.setattr(shell_sandbox, "_enabled", True)
    asked = Asked()
    with use_policy(PermissionPolicy()):
        policy = tool_policy(SimpleNamespace(tools_enabled=True, read_only_tools=False), asked)
    with use_policy(policy):
        yield SimpleNamespace(layout=layout, asked=asked, outside=tmp_path / "outside.txt")


def test_the_setting_is_off_by_default_and_then_nothing_is_wrapped(tmp_path, monkeypatch):
    assert AgentConfig().shell_sandbox is False and shell_sandbox.enabled() is False
    ran = []
    monkeypatch.setattr(code, "run_interruptible", lambda argv, **kw: ran.append((argv, kw)) or SimpleNamespace(stdout="", stderr="", returncode=0))
    with use_policy(_approving()):
        result = code._t_terminal("echo hi", unsandboxed=True, reason="ignored while the sandbox is off")
    assert result["ok"] and "sandboxed" not in result
    assert ran[0][0] == ["/bin/sh", "-c", "echo hi"] and ran[0][1]["env"] is None


def _approving():
    with use_policy(PermissionPolicy()):
        return tool_policy(SimpleNamespace(tools_enabled=True, read_only_tools=False), Asked())


@seatbelt
def test_a_confined_command_writes_in_the_workspace_and_nowhere_else(desk):
    inside = desk.layout.workspace_dir / "made.txt"
    result = code.run_shell(f"echo ok > '{inside}' && echo scratch > here.txt && echo quiet > /dev/null && cat here.txt")
    assert result["ok"] and result["sandboxed"] and result["stdout"].strip() == "scratch", result
    assert inside.read_text().strip() == "ok"

    refused = code.run_shell(f"echo escaped > '{desk.outside}'")
    assert not refused["ok"] and not desk.outside.exists()
    assert "not permitted" in refused["stderr"] and "unsandboxed" in refused["hint"]

    secret = code.run_shell(f"cat '{desk.layout.credentials_dir / 'token'}'")
    assert not secret["ok"] and "private" not in secret["stdout"]

    hooks = desk.layout.workspace_dir / ".git"
    hooks.mkdir()
    assert not code.run_shell(f"echo x > '{hooks / 'config'}'")["ok"] and not (hooks / "config").exists()

    # A child of the command is confined too.
    assert not code.run_shell(f"/bin/sh -c \"/usr/bin/touch '{desk.outside}'\"")["ok"] and not desk.outside.exists()


@seatbelt
def test_the_unsandboxed_escape_is_its_own_approval_and_needs_a_reason(desk):
    terminal = code._t_terminal
    assert not terminal(f"echo x > '{desk.outside}'", unsandboxed=True)["ok"]          # no reason: not run
    assert not desk.outside.exists()

    result = terminal(f"echo out > '{desk.outside}'", unsandboxed=True, reason="write the report next to the project")
    assert result["ok"] and "sandboxed" not in result and desk.outside.read_text().strip() == "out"
    last = desk.asked.requests[-1]
    assert (last.skill, last.operation, last.tier) == ("shell", "run_shell_unsandboxed", PermissionTier.PRIVILEGED)
    assert json.loads(last.summary)["reason"] == "write the report next to the project"

    desk.outside.unlink()
    desk.asked.answer = False                                                          # the owner says no
    with pytest.raises(PermissionDenied):
        terminal(f"echo out > '{desk.outside}'", unsandboxed=True, reason="again")
    assert not desk.outside.exists()


def test_when_the_machine_cannot_confine_the_command_is_refused_not_run(desk, monkeypatch):
    monkeypatch.setattr(shell_sandbox, "SEATBELT", Path("/nonexistent/sandbox-exec"))
    ran = []
    monkeypatch.setattr(code, "run_interruptible", lambda *a, **k: ran.append(a))
    result = code.run_shell("echo hi")
    assert not result["ok"] and "sandbox" in result["error"] and not ran


def test_the_runtime_setting_reaches_the_sandbox():
    shell_sandbox.configure(True)
    assert shell_sandbox.enabled()
    shell_sandbox.configure(False)
    assert not shell_sandbox.enabled()


def test_the_profile_quotes_paths_and_denies_by_default(tmp_path):
    odd = tmp_path / 'a "quoted") (allow default) dir'
    text = shell_sandbox.profile([odd])
    assert "(deny default)" in text and "(allow default)\n" not in text
    assert json.dumps(str(odd)) in text
    assert "(allow network*)" not in text
    with pytest.raises(ValueError):
        shell_sandbox.confine([], [tmp_path])
