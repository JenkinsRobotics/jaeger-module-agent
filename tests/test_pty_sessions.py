"""Interactive terminal sessions: real PTYs, real child processes."""
import os
import time

import pytest

pytest.importorskip("pty")
from jaeger_os.core.safety.permissions import PermissionDenied, PermissionPolicy, use_policy
from jaeger_os.core.tools.tool_registry import get_tool

from jaeger_agent.background.pty_sessions import PtySessionError, PtySessionManager


@pytest.fixture
def pool():
    manager = PtySessionManager(max_sessions=2, max_buffer_chars=2048)
    yield manager
    manager.close_all()


def read_until(pool, pty_id, needle, seen="", timeout=5.0):
    """Everything printed so far (``seen`` + new output) once ``needle`` is in it."""
    deadline = time.monotonic() + timeout
    while needle not in seen and time.monotonic() < deadline:
        seen += pool.read(pty_id, wait_s=0.05)["output"]
    return seen


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_interactive_exchange_with_cat(pool):
    started = pool.start("cat", wait_s=0.1)
    assert started["ok"] and started["running"] and started["exit_code"] is None
    sid = started["pty_id"]

    seen = read_until(pool, sid, "hello jaeger\r\nhello jaeger",
                      pool.write(sid, "hello jaeger", wait_s=0.1)["output"])
    # once echoed by the terminal, once written back by cat: it is a real tty
    assert seen.count("hello jaeger") == 2
    assert pool.read(sid, wait_s=0)["output"] == ""              # a read consumes

    pool.write(sid, "\x04", enter=False, wait_s=0.1)             # Ctrl-D: end of input
    deadline = time.monotonic() + 5
    while pool.read(sid, wait_s=0.05)["running"] and time.monotonic() < deadline:
        pass
    assert pool.read(sid)["exit_code"] == 0

    closed = pool.close(sid)
    assert closed["running"] is False and pool.open_ids() == []
    with pytest.raises(PtySessionError, match="unknown terminal session"):
        pool.read(sid)


def test_prompted_input_reaches_the_program(pool):
    started = pool.start("printf 'name? '; read n; echo \"hi $n\"", wait_s=0.1)
    sid = started["pty_id"]
    assert "name?" in read_until(pool, sid, "name?", started["output"])
    assert "hi Lilith" in read_until(pool, sid, "hi Lilith", pool.write(sid, "Lilith", wait_s=0.1)["output"])


def test_session_cap_and_slot_reuse(pool):
    a = pool.start("cat", wait_s=0)["pty_id"]
    pool.start("cat", wait_s=0)
    with pytest.raises(PtySessionError, match="2 terminal sessions already open"):
        pool.start("cat", wait_s=0)
    pool.close(a)
    assert pool.start("true", wait_s=0.3)["ok"]                  # the freed slot is usable
    assert pool.start("cat", wait_s=0)["ok"]                     # ...and an exited session gives its slot up
    assert len(pool.open_ids()) == 2


def test_retained_output_is_capped(pool):
    started = pool.start("yes 0123456789 | head -c 200000; echo END", wait_s=0)
    # 200 KB through a 2 KB buffer: the child was never blocked by the cap
    assert "END" in read_until(pool, started["pty_id"], "END", started["output"])
    snap = pool.start("yes 0123456789 | head -c 200000; sleep 30", wait_s=1.5)
    assert 0 < len(snap["output"]) <= 2048 and snap["truncated"]   # only the newest 2 KB is kept
    assert not pool.read(snap["pty_id"], wait_s=0)["truncated"]    # the flag is per read


def test_close_kills_the_whole_process_group(pool):
    started = pool.start("sleep 300 & echo child=$!; trap '' TERM; sleep 300", wait_s=0.1)
    sid = started["pty_id"]
    child = int(read_until(pool, sid, "\n", started["output"]).split("child=")[1].split()[0])
    assert alive(child)
    pool.close(sid)                                              # the shell ignores TERM: needs the KILL step
    deadline = time.monotonic() + 3
    while alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not alive(child)


def test_idle_sessions_are_reaped_and_close_all_empties_the_pool():
    pool = PtySessionManager(max_sessions=1, idle_ttl_s=0.2)
    try:
        pool.start("cat", wait_s=0)
        time.sleep(0.4)
        assert pool.start("cat", wait_s=0)["ok"]                 # the idle one was reaped for it
        assert len(pool.open_ids()) == 1
    finally:
        pool.close_all()
    assert pool.open_ids() == []


def test_tool_carries_the_run_shell_gate():
    from jaeger_agent.background.pty_sessions import manager
    from jaeger_agent.skill_registry.toolset_scoping import TOOLSETS

    tool = get_tool("pty")
    assert "pty" in TOOLSETS["code"]
    assert tool.permission_tier == get_tool("terminal").permission_tier == "PRIVILEGED" and tool.dangerous
    asked = []

    class Deny:
        def confirm(self, request):
            asked.append((request.operation, request.tier.name, request.summary))
            return False

    with use_policy(PermissionPolicy(confirmation=Deny())):
        for args in ({"action": "start", "text": "cat"},
                     {"action": "write", "pty_id": "pty_x", "text": "ls"},
                     {"action": "close", "pty_id": "pty_x"}):
            with pytest.raises(PermissionDenied):
                tool.dispatch(args)
        # reading is ungated, and an unknown id is an error result rather than a raise
        assert "unknown terminal session" in tool.dispatch({"action": "read", "pty_id": "pty_x"})["error"]
        assert "unknown action" in tool.dispatch({"action": "resize"})["error"]
    assert [(op, tier) for op, tier, _ in asked] == [
        ("pty_start", "PRIVILEGED"), ("pty_write", "PRIVILEGED"), ("pty_close", "WRITE_LOCAL")]
    assert '"command": "cat"' in asked[0][2] and '"data": "ls"' in asked[1][2]   # the exact text is shown
    assert manager.open_ids() == []

    # The hardline guard sits below the prompt, for typed input too.
    asked.clear()
    with use_policy(PermissionPolicy(confirmation=Deny())):
        assert tool.dispatch({"action": "start", "text": "rm -rf /"}).get("hardline_blocked")
        assert tool.dispatch({"action": "write", "pty_id": "pty_x", "text": "rm -rf /"}).get("hardline_blocked")
    assert not asked and manager.open_ids() == []


def test_tool_end_to_end_when_approved():
    from jaeger_os.core.safety.permissions import AllowAllProvider
    from jaeger_agent.background.pty_sessions import manager

    tool = get_tool("pty")
    with use_policy(PermissionPolicy(confirmation=AllowAllProvider())):
        try:
            sid = tool.dispatch({"action": "start", "text": "cat"})["pty_id"]
            out = tool.dispatch({"action": "write", "pty_id": sid, "text": "ping"})["output"]
            deadline = time.monotonic() + 5
            while out.count("ping") < 2 and time.monotonic() < deadline:
                out += tool.dispatch({"action": "read", "pty_id": sid})["output"]
            assert out.count("ping") == 2
            assert tool.dispatch({"action": "close", "pty_id": sid})["running"] is False
        finally:
            manager.close_all()
    assert manager.open_ids() == []


def test_closing_the_runtime_closes_the_sessions():
    from jaeger_agent.background.pty_sessions import manager
    from jaeger_agent.core.runtime import DefaultAgentRuntime

    pid = None
    try:
        started = manager.start("cat", wait_s=0)
        assert started["running"] and manager.open_ids() == [started["pty_id"]]
        pid = manager._sessions[started["pty_id"]].proc.pid
        DefaultAgentRuntime(adapter=object(), config={"tools_enabled": False}).close()
        assert manager.open_ids() == [] and not alive(pid)
    finally:
        manager.close_all()
