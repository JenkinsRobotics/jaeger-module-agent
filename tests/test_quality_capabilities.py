"""Regression checks for the standalone capability audit (no live robot state)."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from jaeger_agent.core.workspace import DefaultWorkspace, bind
from jaeger_agent.skill_registry.skill_benchmark import benchmark_skill
from jaeger_agent.skill_registry.skill_package import find_skill_dir, package_skill
from jaeger_agent.skill_registry.playbook_skills import discover_playbooks
from jaeger_agent.skill_improvement.skill_maintenance import archive_superseded_versions
from jaeger_agent.ui import schedules
from jaeger_agent.memory import memory, sqlite_store
from test_robot_operator import operator as _operator, wait_for

operator = _operator


@pytest.fixture
def workspace(tmp_path):
    layout = DefaultWorkspace(tmp_path).create()
    bind(layout)
    return layout


def make_skill(layout, name='weather_v1', score=.8):
    folder = layout.skills_dir / name
    (folder / 'tests').mkdir(parents=True, exist_ok=True)
    (folder / 'SKILL.md').write_text('---\nname: weather\ndescription: Review the weather\n---\nFollow the instructions.')
    (folder / 'tests/benchmark.py').write_text('print(' + repr(json.dumps({'score': score, 'passed': 4, 'total': 5})) + ')')
    (folder / 'tests/smoke_test.py').write_text('assert 2 + 2 == 4')
    return folder


def test_benchmark_runs_real_subprocess_records_delta_and_packages(workspace):
    folder = make_skill(workspace)
    first = benchmark_skill(workspace, 'weather')
    assert first['ok'] and first['score'] == .8 and first['delta'] is None
    make_skill(workspace, score=1)
    second = benchmark_skill(workspace, 'weather')
    assert second['ok'] and second['delta'] == pytest.approx(.2)
    assert len((folder / 'tests/benchmark_history.jsonl').read_text().splitlines()) == 2
    packaged = package_skill(workspace, 'weather')
    assert packaged['ok'] and packaged['smoke_test'] == 'pass'


@pytest.mark.parametrize('value', ['wrong', 'NaN', 2, -.1])
def test_invalid_benchmark_scores_return_error(workspace, value):
    make_skill(workspace, score=value)
    assert not benchmark_skill(workspace, 'weather')['ok']


def test_skill_paths_and_linked_payloads_cannot_escape(workspace, tmp_path):
    folder = make_skill(workspace)
    assert find_skill_dir(workspace, '../weather_v1') is None
    assert find_skill_dir(workspace, str(folder)) is None
    (workspace.skills_dir / 'link').symlink_to(folder, target_is_directory=True)
    assert find_skill_dir(workspace, 'link') is None
    (folder / 'tests/benchmark.py').unlink()
    outside = tmp_path / 'outside.py'
    outside.write_text('raise AssertionError("must not execute")')
    (folder / 'tests/benchmark.py').symlink_to(outside)
    assert not benchmark_skill(workspace, 'weather')['ok']
    assert not package_skill(workspace, 'weather')['ok']


def test_package_metadata_cannot_write_outside_output_folder(workspace):
    folder = make_skill(workspace)
    (folder / 'SKILL.md').write_text('---\nname: ../../escape\n---\nBad metadata')
    assert not package_skill(workspace, 'weather')['ok']
    assert not (workspace.root.parent / 'escape-v1.zip').exists()


def test_archived_skills_are_hidden_and_repeated_archive_keeps_both(workspace):
    folder = make_skill(workspace)
    assert any(s.path == folder / 'SKILL.md' for s in discover_playbooks())
    archive_superseded_versions(workspace, 'weather', keep=0)
    assert not any(s.name == 'weather' for s in discover_playbooks())
    make_skill(workspace, score=.9)
    archive_superseded_versions(workspace, 'weather', keep=0)
    assert len(list((workspace.skills_dir / '.archive').iterdir())) == 2
    assert not any(s.name == 'weather' for s in discover_playbooks())


def make_due_schedule():
    row = memory.add_schedule('', 'Run this after the queue becomes available', name='quality-schedule',
                              at=(datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat())
    with sqlite_store.writer() as db:
        db.execute('UPDATE schedules SET next_fire_at = ?', ((datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat(),))
    return row


def test_schedule_failed_dispatch_is_retryable_and_helpers_defer(operator, monkeypatch):
    operator.start()
    wait_for(lambda: operator.status == 'ready')
    operator.settings.automation.enabled = True
    make_due_schedule()
    submit = operator.submit
    def fail(*args, **kwargs):
        raise RuntimeError('queue unavailable')
    monkeypatch.setattr(operator, 'submit', fail)
    with pytest.raises(RuntimeError):
        schedules.tick(operator)
    assert schedules.listing()[0]['status'] == 'active'
    old_helpers = operator.runtime.helpers
    operator.runtime.helpers = SimpleNamespace(active={'one': object()})
    schedules.tick(operator)  # No dispatch while a helper owns the adapter.
    operator.runtime.helpers = old_helpers
    monkeypatch.setattr(operator, 'submit', submit)
    schedules.tick(operator)
    wait_for(lambda: not operator.requests)
    assert schedules.listing()[0]['status'] == 'done'
    assert sum(t['kind'] == 'scheduled' for t in operator.store.tasks()) == 1


def test_legacy_app_controls_are_not_advertised_or_executed():
    from jaeger_agent.tools import host
    from jaeger_os.core.tools.tool_registry import get_tools
    assert not {'set_mode', 'get_mode', 'set_autonomy', 'get_autonomy'} & {t.name for t in get_tools()}
    assert not host._t_set_mode('deep-sleep')['ok']
    assert not host._t_set_autonomy('auto')['ok']


def test_read_only_policy_survives_new_tool_registration(workspace, monkeypatch):
    from jaeger_agent.core.runtime import DefaultAgentRuntime
    from jaeger_agent import ToolDef
    from test_robot_operator import Replay, Empty
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS', '1')
    runtime = DefaultAgentRuntime(config={'read_only_tools': True, 'helpers_enabled': True}, adapter=Replay())
    try:
        parent = runtime.agent_for('review')
        assert all(t.side_effect == 'read' for t in parent.all_tools)
        runtime.extra_tools = [ToolDef('late_hardware', 'Do not admit', Empty, lambda: {}, side_effect='hardware'),
                               ToolDef('late_read', 'Read fixture', Empty, lambda: {}, side_effect='read')]
        parent = runtime.agent_for('review')
        names = {t.name for t in parent.all_tools}
        assert 'late_read' in names and not {'late_hardware', 'delegate_task'} & names
        assert all(t.side_effect == 'read' for t in parent.all_tools)
    finally:
        runtime.close()


def test_desktop_turn_can_write_locally_without_global_bypass(operator):
    from test_robot_operator import Replay
    from jaeger_os.core.safety.permissions import current_policy
    before = current_policy()
    operator.settings.agent.tools_enabled = True
    operator.start()
    wait_for(lambda: operator.status == 'ready')
    operator.runtime._adapter = Replay([
        {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'local-write', 'name': 'write_file', 'arguments': {'path': 'review.txt', 'content': 'verified'}}]},
        {'role': 'assistant', 'content': 'Written.'},
    ])
    operator.runtime._sessions.clear()
    rid = operator.submit('Write review.txt')['request_id']
    wait_for(lambda: rid not in operator.requests)
    assert (operator.layout.skills_dir / 'review.txt').read_text() == 'verified'
    assert current_policy() is before


def test_desktop_permission_policy_does_not_grant_external_effects(operator):
    from jaeger_agent.ui.permissions import tool_policy
    from jaeger_os.core.safety.permissions import PermissionPolicy, PermissionRequest, PermissionTier, PermissionDenied, use_policy
    operator.settings.agent.tools_enabled = True
    with use_policy(PermissionPolicy()):
        policy = tool_policy(operator.settings.agent)
    policy.check(PermissionRequest(PermissionTier.WRITE_LOCAL, 'files', 'write_file'))
    with pytest.raises(PermissionDenied):
        policy.check(PermissionRequest(PermissionTier.EXTERNAL_EFFECT, 'host', 'open_on_host'))
    operator.settings.agent.read_only_tools = True
    with pytest.raises(PermissionDenied):
        policy.check(PermissionRequest(PermissionTier.WRITE_LOCAL, 'files', 'write_file'))


def test_helper_permissions_remain_read_only_with_local_write_parent(workspace):
    from jaeger_agent import JaegerAgent, ToolDef
    from jaeger_agent.core.helpers import BoundedHelpers
    from jaeger_agent.core.runtime_store import RuntimeStore
    from test_robot_operator import Replay, Empty
    from jaeger_os.core.safety.permissions import PermissionPolicy, PermissionTier, AllowAllProvider, requires_tier, use_policy
    calls = []
    @requires_tier(PermissionTier.WRITE_LOCAL, skill='review', operation='nested_write')
    def nested_write():
        calls.append('write')
    # Even incorrect read metadata cannot bypass a nested permission check.
    tool = ToolDef('nested_write', 'Fixture', Empty, nested_write, side_effect='read')
    adapter = Replay([
        {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'one', 'name': 'nested_write', 'arguments': {}}]},
        {'role': 'assistant', 'content': 'The write was refused.'},
    ])
    parent = JaegerAgent(adapter=adapter, tools=[tool])
    store = RuntimeStore(workspace.memory_dir / 'helpers.sqlite3')
    helpers = BoundedHelpers(store)
    try:
        with use_policy(PermissionPolicy(confirmation=AllowAllProvider())):
            result = helpers.spawn('quality', parent, 'Use the fixture tool')
        assert result['status'] == 'completed' and calls == []
    finally:
        helpers.close()
        store.close()


def test_parallel_tools_preserve_turn_permission_context():
    from jaeger_agent import JaegerAgent, ToolDef
    from test_robot_operator import Replay, Empty
    from jaeger_os.core.safety.permissions import PermissionPolicy, PolicyMode, current_policy, use_policy
    seen = []
    def read():
        seen.append(current_policy().mode)
        return {'ok': True}
    tools = [ToolDef(name, 'Read fixture', Empty, read, side_effect='read') for name in ('first', 'second')]
    agent = JaegerAgent(adapter=Replay([
        {'role': 'assistant', 'content': '', 'tool_calls': [{'id': n, 'name': n, 'arguments': {}} for n in ('first', 'second')]},
        {'role': 'assistant', 'content': 'Done'},
    ]), tools=tools)
    with use_policy(PermissionPolicy(mode=PolicyMode.READ_ONLY)):
        agent.run_turn('Read both fixtures')
    assert seen == [PolicyMode.READ_ONLY, PolicyMode.READ_ONLY]
