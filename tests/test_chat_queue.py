"""Exercise desktop queue/steering on the actual serialized runtime, without a model."""
import threading
import pytest
from test_robot_operator import Replay, Empty, wait_for
from jaeger_agent import ToolDef
from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.ui.service import Operator, BusyError


class HeldReply(Replay):
    def __init__(self, tool=False):
        super().__init__()
        self.entered, self.release = threading.Event(), threading.Event()
        self.calls, self.tool = 0, tool

    def call(self, formatted, interrupt_event, **kwargs):
        self.calls += 1
        if self.calls == 1:
            self.entered.set()
            assert self.release.wait(3)
            if self.tool:
                return {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'probe', 'name': 'activity_probe', 'arguments': {}}]}
        return {'role': 'assistant', 'content': 'Finished the requested work.'}


def make_operator(tmp_path, monkeypatch, tool=False):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    adapter = HeldReply(tool)
    app = Operator(tmp_path, runtime_factory=lambda **kw: DefaultAgentRuntime(adapter=adapter, **kw))
    app.settings.voice.enabled = False
    app.settings.agent.helpers_enabled = False
    app.settings.agent.tools_enabled = tool
    app.start()
    wait_for(lambda: app.status == 'ready')
    if tool:
        app.runtime.extra_tools = [ToolDef('activity_probe', 'Read a probe', Empty, lambda: {'ok': True}, side_effect='read')]
    app.submit('Start the task', session='robot')
    assert adapter.entered.wait(3)
    return app, adapter


def test_followups_can_be_edited_removed_and_execute_once_in_order(tmp_path, monkeypatch):
    app, adapter = make_operator(tmp_path, monkeypatch)
    try:
        first = app.submit('First draft', session='robot')['request_id']
        second = app.submit('Remove this', session='robot')['request_id']
        assert [m['id'] for m in app.snapshot()['chat_queue']] == [first, second]
        app.update_chat_queue({'session': 'robot', 'id': first, 'action': 'edit', 'text': 'Edited follow-up'})
        app.update_chat_queue({'session': 'robot', 'id': second, 'action': 'remove'})
        with pytest.raises(BusyError):
            app.update_chat_queue({'session': 'stale', 'id': first, 'action': 'edit', 'text': 'Wrong chat'})
        adapter.release.set()
        wait_for(lambda: not app.requests)
        assert [t['user'] for t in app.store.history('robot')] == ['Start the task', 'Edited follow-up']
        assert app.store.task_by_id(second)['status'] == 'interrupted'
        assert app.snapshot()['chat_queue'] == []
    finally:
        adapter.release.set()
        app.close()


@pytest.mark.parametrize('tool', [True, False])
def test_steering_is_applied_once_or_retained_as_a_normal_followup(tmp_path, monkeypatch, tool):
    app, adapter = make_operator(tmp_path, monkeypatch, tool=tool)
    try:
        rid = app.submit('Use metric units', session='robot')['request_id']
        result = app.update_chat_queue({'session': 'robot', 'id': rid, 'action': 'steer'})
        assert result['delivery'] == 'steering'
        assert app.snapshot()['chat_queue'][0]['delivery'] == 'steering'
        adapter.release.set()
        wait_for(lambda: not app.requests)
        messages = app.runtime.agent_for('robot').messages
        assert sum(m.get('role') == 'user' and m.get('content') == 'Use metric units' for m in messages) == 1
        applied = [e for e in app.activity() if e['event'] == 'steer']
        assert bool(applied) == tool
        assert app.store.task_by_id(rid)['status'] == ('steered' if tool else 'completed')
        assert len(app.store.history('robot')) == (1 if tool else 2)
        assert not app.runtime.agent_for('robot')._steer_queue
    finally:
        adapter.release.set()
        app.close()


def test_idle_steer_is_a_followup_and_bad_queue_actions_do_not_mutate(tmp_path, monkeypatch):
    app, adapter = make_operator(tmp_path, monkeypatch)
    try:
        adapter.release.set()
        wait_for(lambda: not app.requests)
        result = app.steer_chat({'session': 'robot', 'text': 'Next task'})
        assert result['delivery'] == 'queued'
        wait_for(lambda: not app.requests)
        with pytest.raises(BusyError):
            app.update_chat_queue({'session': 'robot', 'id': result['request_id'], 'action': 'remove'})
        assert app.store.history('robot')[-1]['user'] == 'Next task'
    finally:
        app.close()


def test_stop_cancels_pending_guidance_and_followups(tmp_path, monkeypatch):
    app, adapter = make_operator(tmp_path, monkeypatch, tool=True)
    try:
        guidance = app.steer_chat({'session': 'robot', 'text': 'Pending guidance'})['request_id']
        followup = app.submit('Later task', session='robot')['request_id']
        app.stop()
        adapter.release.set()
        wait_for(lambda: not app.requests)
        assert app.store.task_by_id(guidance)['status'] == 'interrupted'
        assert app.store.task_by_id(followup)['status'] == 'interrupted'
        assert not app.runtime.agent_for('robot')._steer_queue
        assert not app.snapshot()['chat_queue']
        assert all(t['user'] not in {'Pending guidance', 'Later task'} for t in app.store.history('robot'))
    finally:
        adapter.release.set()
        app.close()
