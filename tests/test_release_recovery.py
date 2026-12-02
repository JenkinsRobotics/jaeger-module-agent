"""Crash checkpoints and bounded worker deliverables, with actual SQLite reopen."""
from types import SimpleNamespace

import pytest

from jaeger_agent import JaegerAgent
from jaeger_agent.core.helpers import BoundedHelpers, SerializedAdapter
from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.core.runtime_store import RuntimeStore, TASK_CONTEXT
from jaeger_agent.core.workspace import DefaultWorkspace, bind
from jaeger_agent.core.worker_workspace import WorkerWorkspace
from jaeger_agent.ui.service import Operator
from jaeger_agent.ui.work_recovery import inspect, resume
from jaeger_agent.ui.helper_work import dispatch
from test_robot_operator import Replay


def test_checkpoint_captures_inflight_call_before_side_effect_and_survives_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    bind(DefaultWorkspace(tmp_path).create())
    runtime = DefaultAgentRuntime(config={'persist_sessions': True}, adapter=Replay())
    token = TASK_CONTEXT.set({'id': 'original'})
    try:
        agent = runtime.agent_for('robot')
        agent._append_message({'role': 'assistant', 'tool_calls': [{'id': 'call', 'name': 'send_message', 'arguments': {'text': 'once'}}]})
    finally:
        TASK_CONTEXT.reset(token)
        runtime.close()
    store = RuntimeStore(tmp_path / 'memory' / 'runtime.sqlite3')
    assert store.checkpoints.get('original')['uncertain'][0]['name'] == 'send_message'
    store.close()


def test_checkpoint_failure_prevents_tool_dispatch(tmp_path):
    from pydantic import BaseModel
    from jaeger_agent import ToolDef
    class Args(BaseModel):
        pass
    effects = []
    agent = JaegerAgent(adapter=Replay([{'role':'assistant','tool_calls':[{'id':'a','name':'effect','arguments':{}}]}]),
                        tools=[ToolDef('effect','effect',Args,lambda: effects.append(1),side_effect='write')])
    agent.callbacks.checkpoint = lambda _: (_ for _ in ()).throw(OSError('disk full'))
    with pytest.raises(OSError):
        agent.run_turn('do it')
    assert not effects


def test_recovery_is_reviewed_once_and_keeps_goal_provenance(tmp_path, monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    app = Operator(tmp_path, background=False)
    app.status = 'ready'
    app.runtime = SimpleNamespace(helpers=None, close=lambda: None)
    app.store.save_goal('goal', 'Build report', '', 'active')
    app.store.task('old', 'operator', 'Write report', 'running', session='robot', goal_id='goal', work_id='card', work_source='board')
    app.store.checkpoints.save('old', [{'role':'assistant','tool_calls':[{'id':'x','name':'write_file','arguments':{}}]}])
    app.store.recover_tasks()
    with pytest.raises(ValueError, match='Review uncertain'):
        resume(app, 'old')
    result = resume(app, 'old', 'Checked the file: it was created. Continue with verification.')
    task = app.store.task_by_id(result['request_id'])
    assert task['goal_id'] == 'goal' and task['work_id'] == 'card'
    assert task['session'] != 'robot'
    assert app.store.load(task['session'])[-1]['role'] == 'tool'
    assert not inspect(app, 'old')['can_continue']
    with pytest.raises(ValueError, match='already'):
        resume(app, 'old', 'again')
    app.runtime = None
    app.close()


def test_worker_paths_validation_and_no_overwrite(tmp_path):
    source = tmp_path / 'workspace'
    source.mkdir()
    (source / 'report.py').write_text('value = 1\n')
    worker = WorkerWorkspace(tmp_path / 'workers', 'worker1')
    worker.seed(source, ['report.py'])
    for path in ['../secret', '/tmp/escape', '.env', 'dir/../escape']:
        with pytest.raises(ValueError):
            worker.write(path, 'bad')
    (worker.files / 'escape').symlink_to(source / 'report.py')
    with pytest.raises(ValueError):
        worker.write('escape', 'bad')
    (worker.files / 'escape').unlink()
    worker.write('report.py', 'broken (')
    with pytest.raises(ValueError, match='syntax'):
        worker.publish(source, worker.review()['review_token'])
    worker.write('report.py', 'value = 2\n')
    review = worker.review()
    assert '-value = 1' in review['files'][0]['diff']
    worker.publish(source, worker.review()['review_token'])
    assert (source / 'report.py').read_text() == 'value = 1\n'
    assert (source / 'delegated/worker1/report.py').read_text() == 'value = 2\n'
    with pytest.raises(ValueError, match='already'):
        worker.publish(source, worker.review()['review_token'])


def test_build_helper_runs_existing_loop_with_only_private_tools(tmp_path):
    workspace = DefaultWorkspace(tmp_path).create()
    store = RuntimeStore(workspace.memory_dir / 'runtime.sqlite3')
    replies = [{'role':'assistant', 'tool_calls':[{'id':'a','name':'worker_write_file','arguments':{'path':'report.json','content':'{"ok": true}'}}]},
               {'role':'assistant','content':'Created report.json. Behavioral tests were not run.'}]
    parent = JaegerAgent(adapter=SerializedAdapter(Replay(replies)), tools=[])
    helper = BoundedHelpers(store, workspace=workspace, allow_writes=True)
    from jaeger_os.core.safety.permissions import PermissionPolicy, AllowAllProvider, use_policy
    with use_policy(PermissionPolicy(confirmation=AllowAllProvider())):
        result = helper.spawn('robot', parent, 'Build report', mode='build')
    assert result['status'] == 'completed'
    review = WorkerWorkspace(workspace.root / 'workers', result['id']).review()
    assert review['files'][0]['path'] == 'report.json'
    assert store.checkpoints.get(result['id'])['messages']
    helper.close()
    store.close()


def test_async_helper_result_returns_to_parent_once_without_redelegation(tmp_path, monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    app = Operator(tmp_path, background=False)
    app.status = 'ready'
    app.store.task('parent', 'operator', 'Research', 'completed', session='robot')
    app.store.task('child', 'robot', 'Find evidence', 'completed', 'Evidence found', kind='helper')
    app.store.helper_returns.add('child', 'robot', app.store.task_by_id('parent'))
    result = dispatch(app)
    task = app.store.task_by_id(result['request_id'])
    assert task['kind'] == 'helper_followup' and 'Evidence found' in task['task']
    assert dispatch(app) is None
    app.close()


def test_worker_publish_rejects_changed_files_since_review(tmp_path):
    worker = WorkerWorkspace(tmp_path / 'workers', 'one')
    worker.seed(tmp_path, [])
    worker.write('answer.txt', 'Reviewed answer')
    token = worker.review()['review_token']
    worker.write('answer.txt', 'Changed answer')
    with pytest.raises(ValueError, match='changed since review'):
        worker.publish(tmp_path / 'workspace', token)


def test_host_readonly_policy_blocks_worker_files_even_when_config_enabled(tmp_path):
    from jaeger_os.core.safety.permissions import PermissionPolicy, PolicyMode, PermissionDenied, use_policy
    workspace = DefaultWorkspace(tmp_path).create()
    store = RuntimeStore(workspace.memory_dir / 'runtime.sqlite3')
    helper = BoundedHelpers(store, workspace=workspace, allow_writes=True)
    parent = JaegerAgent(adapter=Replay(), tools=[])
    with use_policy(PermissionPolicy(mode=PolicyMode.READ_ONLY)), pytest.raises(PermissionDenied):
        helper.spawn('robot', parent, 'Build a file', mode='build')
    assert not (workspace.root / 'workers').exists()
    helper.close()
    store.close()


def test_stop_pauses_durable_helper_followups(tmp_path, monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    app = Operator(tmp_path, background=False)
    app.status = 'ready'
    app.store.task('parent', 'operator', 'Research', 'completed', session='robot')
    app.store.task('child', 'robot', 'Find evidence', 'completed', 'Evidence', kind='helper')
    app.store.helper_returns.add('child', 'robot', app.store.task_by_id('parent'))
    app.stop()
    assert dispatch(app) is None
    from jaeger_agent.ui.settings import load
    assert not load(app.settings_path).agent.helper_auto_followup
    app.close()


def test_deleted_chat_drops_private_checkpoints_and_cannot_be_recovered(tmp_path):
    store = RuntimeStore(tmp_path / 'state.sqlite3')
    store.add_conversation('chat')
    store.task('task', 'operator', 'Private', 'interrupted', session='chat')
    store.checkpoints.save('task', [{'role':'user', 'content':'Private'}])
    store.delete_conversation('chat')
    assert not store.checkpoints.get('task')['messages']
    assert not store.task_by_id('task')['session']
    store.close()


def test_interrupted_tool_result_is_reviewed_without_duplicate_protocol_reply(tmp_path):
    from jaeger_agent.core.work_checkpoints import recovered_messages
    store = RuntimeStore(tmp_path / 'state.sqlite3')
    messages = [{'role':'assistant','tool_calls':[{'id':'c','name':'write_file','arguments':{}}]},
                {'role':'tool','tool_call_id':'c','content':'Tool interrupted; outcome unknown'},
                {'role':'assistant','content':'Stopped'}]
    store.checkpoints.save('task', messages)
    checkpoint = store.checkpoints.get('task')
    assert checkpoint['uncertain'] and not checkpoint['unanswered']
    assert recovered_messages(checkpoint) == messages
    store.close()
