"""Real dispatch must wait for the exact command, without weakening host policy."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
from types import SimpleNamespace

import pytest
from jaeger_os.core.safety.permissions import PermissionPolicy, PermissionTier, PermissionRequest, PolicyMode, PermissionDenied, use_policy
from jaeger_os.core.tools.tool_registry import get_tool
from jaeger_agent.ui.approvals import Approvals
from jaeger_agent.ui.permissions import tool_policy
from jaeger_agent.tools.code import run_shell


@pytest.mark.parametrize("approved", [True, False])
def test_terminal_one_action_approval(tmp_path, approved):
    config = SimpleNamespace(tools_enabled=True, read_only_tools=False)
    app = SimpleNamespace(closed=False, settings=SimpleNamespace(agent=config), emit=lambda *a, **k: None)
    approvals = Approvals(app, timeout=3)
    target = tmp_path / "proof"
    command = f"printf confirmed > '{target}'"
    with use_policy(PermissionPolicy()):
        policy = tool_policy(config, approvals)

    def dispatch():
        with use_policy(policy):
            return get_tool("terminal").dispatch({"command": command, "timeout_s": 5})

    assert get_tool("terminal").permission_tier == "PRIVILEGED"
    with ThreadPoolExecutor() as pool:
        future = pool.submit(dispatch)
        deadline = time.monotonic() + 2
        while not approvals.listing() and time.monotonic() < deadline:
            time.sleep(.01)
        row = approvals.listing()[0]
        assert json.loads(row["summary"]) == {"command": command, "timeout_s": 5}
        assert not target.exists()
        approvals.decide(row["id"], approved)
        if approved:
            assert future.result()["ok"] and target.read_text() == "confirmed"
        else:
            with pytest.raises(PermissionDenied):
                future.result()
            assert not target.exists()
        assert not approvals.listing()


@pytest.mark.parametrize("mode", [PolicyMode.READ_ONLY, PolicyMode.PAUSED])
def test_terminal_cannot_escape_host_restrictions(mode):
    asked = []
    with use_policy(PermissionPolicy(mode=mode)):
        policy = tool_policy(SimpleNamespace(tools_enabled=True, read_only_tools=False), SimpleNamespace(confirm=lambda r: asked.append(r)))
    with use_policy(policy), pytest.raises(PermissionDenied):
        run_shell("true")
    assert not asked


def test_custom_host_denial_and_hardware_are_not_overridden():
    asked = []
    class HostDeny:
        def confirm(self, request):
            return False
    for host in [PermissionPolicy(), PermissionPolicy(confirmation=HostDeny())]:
        with use_policy(host):
            policy = tool_policy(SimpleNamespace(tools_enabled=True, read_only_tools=False), SimpleNamespace(confirm=lambda r: asked.append(r)))
        with pytest.raises(PermissionDenied):
            policy.check(PermissionRequest(PermissionTier.HARDWARE, "robot", "move", ""))
        if isinstance(host.confirmation, HostDeny):
            with use_policy(policy), pytest.raises(PermissionDenied):
                run_shell("true")
    assert not asked


def test_hardline_is_checked_before_desktop_prompt():
    asked = []
    with use_policy(PermissionPolicy()):
        policy = tool_policy(SimpleNamespace(tools_enabled=True, read_only_tools=False), SimpleNamespace(confirm=lambda r: asked.append(r)))
    with use_policy(policy):
        result = run_shell("rm -rf /")
    assert not result["ok"]
    assert not asked
