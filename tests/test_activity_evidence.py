import json

from activity_fixture import evidence
from jaeger_agent.core import activity_files
from jaeger_agent.core.tool_activity import ToolActivity, safe
from jaeger_agent.core.runtime_store import RuntimeStore
from jaeger_agent.core.workspace import DefaultWorkspace, bind


def test_real_file_edits_commands_and_failures_have_distinct_ids(tmp_path):
    events = evidence(tmp_path)
    results = [e["data"] for e in events if e.get("data", {}).get("phase") == "result"]
    assert len(results) == 5
    assert len({row["call_id"] for row in results}) == 5  # model reused its id
    assert results[0]["files"][0]["kind"] == "created"
    edit = results[1]["files"][0]
    assert edit["kind"] == "edited" and "-Opening scene" in edit["diff"] and "+Opening scene — lights on" in edit["diff"]
    assert results[2]["result"]["stdout"] == "Outline check complete\n"
    assert results[3]["ok"] is False and results[3]["result"]["exit_code"] == 2
    assert results[4]["ok"] is False and results[4]["files"] == []


def test_preview_never_reads_secret_escape_or_binary_and_bounds_large_files(tmp_path):
    layout = DefaultWorkspace(tmp_path / "instance").create()
    bind(layout)
    outside = tmp_path / "private.txt"
    outside.write_text("private data")
    (layout.workspace_dir / "escape.txt").symlink_to(outside)
    (layout.workspace_dir / ".env").write_text("PRIVATE_SECRET=not-for-the-ui")
    for path in ["workspace/escape.txt", "workspace/.env", "../private.txt"]:
        assert "text" not in activity_files.snapshot(path)
    (layout.workspace_dir / "image.bin").write_bytes(b"\0\xff")
    assert "text" not in activity_files.snapshot("workspace/image.bin")
    (layout.workspace_dir / "large.txt").write_text("x" * 100000)
    assert "text" not in activity_files.snapshot("workspace/large.txt")


def test_secret_records_and_long_results_remain_valid_structured_data():
    rows = []
    observe = ToolActivity(lambda name, record: rows.append(record))
    observe("get_credential", "start", {"call_id": "s", "arguments": {"name": "test"}})
    observe("get_credential", "result", {"call_id": "s", "result": {"value": "do-not-store"}, "elapsed_s": .1})
    assert "do-not-store" not in json.dumps(rows)
    bounded = safe({"password": "do-not-store", "nested": {"token": "also-secret"}, "stdout": "x" * 100000})
    assert bounded["password"] == bounded["nested"]["token"] == "[redacted]"
    assert "truncated" in bounded["stdout"] and len(json.dumps(bounded)) < 20000


def test_conversation_filter_precedes_history_limit(tmp_path):
    store = RuntimeStore(tmp_path / "activity.sqlite3")
    store.activity({"request_id": "a", "session": "first", "event": "user", "text": "Keep this"})
    for i in range(510):
        store.activity({"request_id": str(i), "session": "second", "event": "user"})
    assert store.activity(session="first")[0]["text"] == "Keep this"
    store.close()


def test_observer_failure_cannot_change_tool_execution():
    from jaeger_agent.loop.callbacks import AgentCallbacks
    callbacks = AgentCallbacks(tool_event=lambda *_: (_ for _ in ()).throw(RuntimeError("broken observer")))
    callbacks.on_tool_event("test", "start", {"call_id": "x"})


def test_parallel_duplicates_finish_their_own_activity_record():
    from test_robot_operator import Replay, Empty
    from jaeger_agent import JaegerAgent, ToolDef
    from jaeger_agent.loop.callbacks import AgentCallbacks
    rows, calls = [], []
    tool = ToolDef("probe", "Probe", Empty, lambda: calls.append(1) or {"ok": True}, side_effect="read")
    agent = JaegerAgent(adapter=Replay(), tools=[tool], callbacks=AgentCallbacks(
        tool_event=ToolActivity(lambda name, row: rows.append(row))))
    agent._dispatch_parallel([{"id": "same", "name": "probe", "arguments": {}}, {"id": "same", "name": "probe", "arguments": {}}])
    starts = [r for r in rows if r["phase"] == "start"]
    ends = [r for r in rows if r["phase"] == "result"]
    assert calls == [1] and len(starts) == len(ends) == 2
    assert {r["call_id"] for r in starts} == {r["call_id"] for r in ends}
    assert ends[1]["result"]["duplicate_of"] == ends[0]["call_id"]


def test_helper_tools_are_visible_and_keep_their_parent_session(tmp_path):
    from test_robot_operator import Replay, Empty
    from jaeger_agent import JaegerAgent, ToolDef
    from jaeger_agent.core.helpers import BoundedHelpers
    rows = []
    adapter = Replay([{"role": "assistant", "tool_calls": [{"id": "probe", "name": "probe", "arguments": {}}]}, {"role": "assistant", "content": "Verified"}])
    parent = JaegerAgent(adapter=adapter, tools=[ToolDef("probe", "Probe", Empty, lambda: {"value": 42}, side_effect="read")])
    store = RuntimeStore(tmp_path / 'helpers.sqlite3')
    helpers = BoundedHelpers(store, emit=lambda kind, data: rows.append((kind, data)))
    try:
        result = helpers.spawn('original-chat', parent, 'Read the probe')
        tools = [data for kind, data in rows if kind == 'tool']
        assert result['status'] == 'completed'
        assert len(tools) == 2
        assert all(row['session'] == 'original-chat' and row['helper_id'] == result['id'] for row in tools)
        assert tools[1]['result'] == {'value': 42}
    finally:
        helpers.close()
        store.close()
