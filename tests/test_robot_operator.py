"""Robot runtime/management contracts exercised without models or hardware."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel
import pytest

from jaeger_agent import JaegerAgent, ProviderAdapter, ToolDef
from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.core.runtime_store import RuntimeStore
from jaeger_agent.core.workspace import DefaultWorkspace, bind
from jaeger_agent.core.integrations import Integration, Integrations
from jaeger_agent.core.helpers import BoundedHelpers, SerializedAdapter
from jaeger_agent.loop.budget import TurnLimits
from jaeger_agent.ui.service import Operator, BusyError
from jaeger_agent.ui.host import create_server


class Replay(ProviderAdapter):
    name = 'operator-test'
    def __init__(self, replies=None):
        self.replies = iter(replies or [{'role':'assistant', 'content':'hello'}] * 30)
        self.seen = []
    def format_messages(self, messages, tools, system):
        self.seen = list(messages)
        return messages
    def call(self, formatted, interrupt_event, **kwargs):
        return next(self.replies)
    def parse_response(self, raw):
        return raw
    def supports(self, feature):
        return False


class Empty(BaseModel):
    pass


def wait_for(predicate):
    until = time.monotonic() + 3
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.01)
    assert predicate()


def test_budget_blocks_excess_actions_within_a_single_batch():
    calls=[]
    tools=[ToolDef(n,n,Empty,lambda name=n: calls.append(name) or {'ok':True},side_effect='write') for n in ('first','second','third')]
    response={'role':'assistant','content':'','tool_calls':[{'id':n,'name':n,'arguments':{}} for n in ('first','second','third')]}
    agent=JaegerAgent(adapter=Replay([response]),tools=tools,turn_limits=TurnLimits(tool_calls=2))
    agent.run_turn('Do three actions')
    assert calls == ['first','second']
    assert 'budget exhausted' in agent.last_halt_reason
    assert len([m for m in agent.messages if m.get('role')=='tool']) == 3


def test_cancel_prevents_the_next_serial_action():
    calls=[]
    agent=None
    def first():
        calls.append('first')
        agent.interrupt()
        return {'ok':True}
    tools=[ToolDef('first','first',Empty,first,side_effect='hardware'),
           ToolDef('second','second',Empty,lambda: calls.append('second'),side_effect='hardware')]
    response={'role':'assistant','content':'','tool_calls':[{'id':n,'name':n,'arguments':{}} for n in ('first','second')]}
    agent=JaegerAgent(adapter=Replay([response]),tools=tools,turn_limits=TurnLimits())
    agent.run_turn('move')
    assert calls == ['first']
    assert agent.last_halt_reason == 'interrupted'


def test_runtime_restores_history_and_new_topic_preserves_archive(tmp_path,monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS','1')
    bind(DefaultWorkspace(tmp_path).create())
    cfg={'tools_enabled':False,'persist_sessions':True}
    runtime=DefaultAgentRuntime(config=cfg,adapter=Replay())
    assert runtime.agent_for('robot').context_guard is not None
    assert runtime.run_turn('remember this',session_key='robot').text == 'hello'
    runtime.close()
    other=DefaultAgentRuntime(config=cfg,adapter=Replay())
    assert other.agent_for('robot').messages[0]['content'] == 'remember this'
    other.clear_session('robot')
    assert other.agent_for('robot').messages == []
    assert len(other.store.history('robot')) == 1
    other.close()


def test_crash_recovery_marks_tasks_interrupted_without_replay(tmp_path):
    store=RuntimeStore(tmp_path/'state.db')
    store.task('a','robot','read','running')
    store.task('b','robot','read','completed','done')
    store.recover_tasks()
    assert {t['id']:t['status'] for t in store.tasks()} == {'a':'interrupted','b':'completed'}
    store.close()


def test_helper_inherits_only_read_tools_and_cannot_recurse(tmp_path):
    called=[]
    response={'role':'assistant','content':'','tool_calls':[{'id':'x','name':'motor','arguments':{}}]}
    adapter=SerializedAdapter(Replay([response,{'role':'assistant','content':'Motor unavailable.'}]))
    parent=JaegerAgent(adapter=adapter,tools=[ToolDef('motor','motor',Empty,lambda:called.append(1),side_effect='hardware')])
    store=RuntimeStore(tmp_path/'state.db')
    helpers=BoundedHelpers(store)
    result=helpers.spawn('robot',parent,'Move the motor')
    assert not called
    assert result['status']=='completed'
    assert store.tasks()[0]['parent']=='robot'
    helpers.close()
    store.close()


def test_helper_parent_cancellation_reaches_running_inference(tmp_path):
    started=threading.Event()
    class Slow(Replay):
        def call(self,formatted,interrupt_event,**kwargs):
            started.set()
            assert interrupt_event.wait(2)
            return {'role':'assistant','content':'late'}
    parent=JaegerAgent(adapter=SerializedAdapter(Slow()),tools=[])
    store=RuntimeStore(tmp_path/'state.db')
    helpers=BoundedHelpers(store)
    helpers.spawn('robot',parent,'wait',wait=False)
    assert started.wait(1)
    helpers.cancel(parent='robot')
    wait_for(lambda:not helpers.active)
    assert store.tasks()[0]['status']=='interrupted'
    helpers.close()
    store.close()


def test_mcp_discovery_does_not_grant_execution(monkeypatch):
    manager=Integrations([Integration(name='service',url='http://localhost:1234/mcp')])
    called=[]
    async def fake(cfg,tool=None,arguments=None):
        called.append(tool)
        return {'ok':True,'tools':[{'name':'move_motor'}]}
    monkeypatch.setattr(manager,'_request',fake)
    assert manager.request('service')['ok']
    assert not manager.request('service','move_motor')['ok']
    assert called == [None]
    assert manager.tools() == []


@pytest.fixture
def operator(tmp_path,monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS','1')
    op=Operator(tmp_path,runtime_factory=lambda **kw:DefaultAgentRuntime(adapter=Replay(),**kw))
    op.settings.agent.tools_enabled=False
    op.settings.agent.helpers_enabled=False
    yield op
    op.close()


def test_operator_uses_one_runtime_and_retains_transcript(operator):
    operator.start()
    wait_for(lambda:operator.status=='ready')
    runtime=operator.runtime
    operator.submit('hi')
    wait_for(lambda:not operator.requests)
    assert operator.runtime is runtime
    assert operator.store.history('robot')[0]['answer']=='hello'
    assert operator.store.tasks()[0]['status']=='completed'
    operator.reset()
    assert operator.store.history('robot')
    assert operator.store.load('robot')
    assert operator.session != 'robot'
    assert not operator.conversation()['history']
    assert not operator.runtime.agent_for(operator.session).messages


def test_operator_conversations_restore_context_activity_and_selected_chat(operator):
    operator.start()
    wait_for(lambda: operator.status == 'ready')
    runtime = operator.runtime
    operator.submit('Remember cobalt')
    wait_for(lambda: not operator.requests)
    operator.reset()
    second = operator.session
    assert operator.activity() == []
    operator.submit('A different conversation')
    wait_for(lambda: not operator.requests)
    assert runtime.adapter.seen[0]['content'] == 'A different conversation'
    operator.select_conversation('robot')
    assert operator.runtime is runtime
    assert operator.conversation()['history'][0]['user'] == 'Remember cobalt'
    assert any(e['text'] == 'Remember cobalt' for e in operator.activity())
    assert not any(e['text'] == 'A different conversation' for e in operator.activity())
    operator.submit('What did I say?')
    wait_for(lambda: not operator.requests)
    assert runtime.adapter.seen[0]['content'] == 'Remember cobalt'
    operator.select_conversation(second)
    assert operator.store.active_conversation() == second
    # Reopening the application restores selection; no task or inference is replayed.
    reopened = Operator(operator.root)
    try:
        assert reopened.session == second
        assert reopened.conversation()['history'][0]['user'] == 'A different conversation'
        assert reopened.runtime is None
    finally:
        reopened.close()


def test_conversation_switch_rejects_busy_stale_and_internal_sessions(operator):
    operator.store.record('helper-private', 'hidden helper', 'result', 'completed')
    with pytest.raises(ValueError, match='not found'):
        operator.select_conversation('helper-private')
    operator.requests['busy'] = threading.Event()
    with pytest.raises(BusyError):
        operator.reset()
    with pytest.raises(BusyError):
        operator.select_conversation('robot')
    operator.requests.clear()
    operator.reset()
    with pytest.raises(BusyError, match='another window'):
        operator.submit('stale window', session='robot')
    assert len(operator.store.conversations()) == 2


def test_voice_conversation_switch_uses_existing_engine_on_worker(operator):
    from types import SimpleNamespace
    operator.start()
    wait_for(lambda: operator.status == 'ready')
    runtime, calls = operator.runtime, []
    class Engine:
        extra_prompt = 'The robot persona'
        config = SimpleNamespace(model_copy=lambda update: update)
        def switch_session(self, key, prompt, *, warmup):
            calls.append((key, prompt, warmup, threading.current_thread()))
        def force_listen(self):
            pass
        def close(self):
            runtime.close()
    engine = operator.engine = Engine()
    result = operator.reset()
    wait_for(lambda: not operator.requests)
    assert operator.status == 'ready'
    assert operator.engine is engine and operator.runtime is runtime
    assert calls == [(result['session'], engine.extra_prompt, False, operator.worker)]
    assert engine.config['session_key'] == operator.session


def test_conversation_api_keeps_history_and_origin_guard(operator):
    operator.store.record('robot', 'Previous conversation', 'Reply', 'completed')
    server = create_server(operator, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_address[1]}'
    def post(path, body, origin=None):
        headers = {'Content-Type':'application/json', 'X-Jaeger-Request':'1'}
        if origin:
            headers['Origin'] = origin
        return urlopen(Request(base+path, data=json.dumps(body).encode(), headers=headers))
    try:
        with post('/api/topic', {}) as response:
            assert json.load(response)['session'] != 'robot'
        with urlopen(base+'/api/conversation') as response:
            value = json.load(response)
            assert value['history'] == []
            assert any(c['title'] == 'Previous conversation' for c in value['conversations'])
        with pytest.raises(HTTPError) as exc:
            post('/api/conversation/select', {'session':'robot'}, 'https://hostile.example')
        assert exc.value.code == 403
        with post('/api/conversation/select', {'session':'robot'}):
            pass
        with urlopen(base+'/api/conversation') as response:
            assert json.load(response)['history'][0]['user'] == 'Previous conversation'
    finally:
        server.shutdown()
        server.server_close()


def test_chat_export_keeps_all_turns_and_refuses_other_sessions_and_origins(operator):
    for i in range(601):
        operator.store.record('robot', f'Question {i}', f'Answer {i}', 'completed')
    operator.store.add_conversation('other')
    operator.store.record('other', 'Other question', 'Other private answer', 'completed')
    operator.store.record('helper-private', 'Helper task', 'Helper private answer', 'completed')
    server = create_server(operator, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_address[1]}'
    try:
        with urlopen(base + '/api/conversation') as response:
            assert len(json.load(response)['history']) == 100
        with urlopen(base + '/api/conversation/export?session=robot') as response:
            value = json.load(response)
            assert len(value['history']) == 601
            assert value['history'][0]['answer'] == 'Answer 0'
            assert value['history'][-1]['answer'] == 'Answer 600'
            assert 'private answer' not in json.dumps(value)
        assert len(operator.store.export_conversations()) == 2
        assert len(operator.store.export_conversations('robot')) == 1
        for session in ('other', 'helper-private', ''):
            with pytest.raises(HTTPError) as exc:
                urlopen(base + '/api/conversation/export?session=' + session)
            assert exc.value.code == 422
        with pytest.raises(HTTPError) as exc:
            urlopen(Request(base + '/api/conversation/export?session=robot',
                            headers={'Origin': 'https://hostile.example'}))
        assert exc.value.code == 403
        assert operator.session == 'robot'
        assert operator.store.history('robot')[-1]['answer'] == 'Answer 600'
    finally:
        server.shutdown()
        server.server_close()


def test_slow_sse_consumer_gets_resync_instead_of_unbounded_queue(operator):
    listener=operator.listen()
    for i in range(300):
        operator.emit('state',str(i))
    assert listener.qsize()<=256
    assert any(listener.get_nowait()['event']=='resync' for _ in range(listener.qsize()))


def test_rejects_configuration_change_during_work(operator):
    operator.requests['test']=threading.Event()
    with pytest.raises(BusyError):
        operator.apply(operator.settings.model_dump())
    assert not operator.settings_path.exists()
    operator.requests.clear()


def test_http_rejects_cross_origin_mutation_and_serves_real_settings(operator):
    server=create_server(operator,0)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base=f'http://127.0.0.1:{server.server_address[1]}'
    try:
        with urlopen(base+'/api/settings') as response:
            assert json.load(response)['robot_name']=='Jaeger'
        with urlopen(base+'/api/avatar/icon.png') as response:
            assert response.status == 204
        operator.avatar.latest_frame = (0, 0, 0, b'')
        with urlopen(base+'/api/avatar/icon.png') as response:
            assert response.status == 204
        operator.avatar.latest_frame = (32, 32, 1, bytes([20, 120, 230]) * 32 * 32)
        with urlopen(base+'/api/avatar/icon.png') as response:
            assert response.headers['Content-Type'] == 'image/png'
            assert response.read().startswith(b'\x89PNG')
        assert operator.avatar.body is None
        request=Request(base+'/api/stop',data=b'{}',headers={'Content-Type':'application/json','X-Jaeger-Request':'1','Origin':'https://hostile.example'})
        with pytest.raises(HTTPError) as exc:
            urlopen(request)
        assert exc.value.code==403
        request=Request(base+'/api/memory',data=json.dumps({'key':'robot_name','value':'Mochi'}).encode(),headers={'Content-Type':'application/json','X-Jaeger-Request':'1'})
        with urlopen(request) as response:
            assert json.load(response)['ok']
        with urlopen(base+'/api/memory') as response:
            assert json.load(response)['robot_name']=='Mochi'
    finally:
        server.shutdown()
        server.server_close()


def test_stale_result_pruning_retains_full_evidence(tmp_path):
    from jaeger_agent.util.context_guard import ContextBudget, ContextGuard
    guard=ContextGuard(ContextBudget(artifact_dir=tmp_path,prune_stale_results=True))
    messages=[{'role':'tool','name':'read','tool_call_id':str(i),'content':str(i)*4000} for i in range(6)]
    pruned=guard.prune_stale_results(messages)
    assert len(pruned)==6
    assert '[earlier tool output:' in pruned[0]['content']
    assert pruned[2:]==messages[2:]
    assert messages[0]['content']=='0'*4000
    files=list(tmp_path.iterdir())
    assert len(files)==2
    assert sorted(p.read_text() for p in files)==['0'*4000,'1'*4000]
    guard.prune_stale_results(pruned)
    assert len(list(tmp_path.iterdir()))==2


def test_deadline_reaches_streaming_model_and_reports_incomplete(tmp_path,monkeypatch):
    monkeypatch.setenv('JAEGER_AGENT_NO_SKILLS','1')
    bind(DefaultWorkspace(tmp_path).create())
    class Slow(Replay):
        def call(self,formatted,interrupt_event,**kwargs):
            assert interrupt_event.wait(2)
            return {'role':'assistant','content':'late'}
    runtime=DefaultAgentRuntime(config={'tools_enabled':False,'turn_timeout_s':1},adapter=Slow())
    result=runtime.run_turn('wait')
    assert result.outcome=='incomplete'
    assert result.halt_reason=='turn time budget exhausted'
    runtime.close()


def test_local_endpoint_uses_sdk_placeholder_without_cloud_credentials(monkeypatch):
    from jaeger_agent.core.config import AgentConfig
    from jaeger_agent.core.runtime import build_adapter
    from jaeger_agent.adapters import openai
    seen = {}
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(openai, "OpenAIAdapter", lambda **kwargs: seen.update(kwargs))
    build_adapter(AgentConfig(provider="openai", model="local", base_url="http://127.0.0.1:8091/v1"))
    assert seen["api_key"] == "local"
    build_adapter(AgentConfig(provider="openai", model="private", base_url="https://example.com/v1"))
    assert seen["api_key"] is None


def test_mlx_config_selects_existing_local_adapter(monkeypatch):
    from jaeger_agent.core.config import AgentConfig
    from jaeger_agent.core.runtime import build_adapter
    from jaeger_agent.adapters.mlx import MLXAdapter
    result = build_adapter(AgentConfig(provider="mlx", model_path="local-model-directory"))
    assert isinstance(result, MLXAdapter)
    assert result.model_path == "local-model-directory"


def test_appearance_changes_do_not_restart_active_primary(tmp_path):
    app = Operator(tmp_path, runtime_factory=lambda **kw: DefaultAgentRuntime(adapter=Replay(), **kw))
    try:
        app.status = "working"
        before = app.runtime
        assert app.settings.appearance.agent_icon_pack == ""
        app.appearance({"app_icon":"shield", "menu_icon":"pillbot", "menu_style":"classic", "agent_icon_pack":"jaeger"})
        assert app.runtime is before and app.status == "working"
        from jaeger_agent.ui.settings import load
        assert load(app.settings_path).appearance.app_icon == "shield"
        assert load(app.settings_path).appearance.agent_icon_pack == "jaeger"
        assert load(app.settings_path).appearance.menu_icon == "pillbot"
        app.configure_avatar({**app.settings.avatar.model_dump(), "enabled": False, "pack": "mochi"})
        assert app.runtime is before and app.status == "working"
        assert app.events[-1]["event"] == "settings"
        assert app.settings.appearance.agent_icon_pack == "jaeger"
        with pytest.raises(ValueError):
            app.appearance({"agent_icon_pack":"../../other"})
        with pytest.raises(ValueError):
            app.appearance({"app_icon":"../../other"})
    finally:
        app.close()


def test_chat_speech_toggle_keeps_loaded_model_and_rejects_busy_changes(tmp_path):
    from types import SimpleNamespace
    from jaeger_agent.core.config import MultimodalConfig
    from jaeger_agent.ui.settings import load
    app = Operator(tmp_path, background=False)
    runtime = SimpleNamespace(helpers=None, last_usage={})
    app.runtime = runtime
    app.engine = SimpleNamespace(config=MultimodalConfig(output_mode="speech"))
    app.settings.voice.enabled = True
    app.status = "ready"
    try:
        result = app.configure_chat({"voice": {"speak_replies": False}})
        assert result["restarted"] is False
        assert app.runtime is runtime and app.jobs.empty()
        assert app.engine.config.output_mode == "text"
        assert load(app.settings_path).voice.speak_replies is False
        app.configure_chat({"voice": {"speak_replies": True}})
        assert app.engine.config.output_mode == "speech"
        app.status = "working"
        with pytest.raises(BusyError):
            app.configure_chat({"voice": {"speak_replies": False}})
        assert app.settings.voice.speak_replies is True
    finally:
        app.engine = app.runtime = None
        app.close()


def test_chat_patch_preserves_unrelated_settings_and_validates(tmp_path):
    app = Operator(tmp_path, background=False)
    app.settings.robot_name = "My robot"
    app.settings.avatar.accent = "#abcdef"
    try:
        with pytest.raises(ValueError):
            app.configure_chat({"appearance": {"menu_icon": "legacy"}})
        with pytest.raises(ValueError):
            app.configure_chat({"agent": {"made_up_setting": True}})
        result = app.configure_chat({"agent": {"temperature": 0.4}})
        assert result["restarted"] is True
        assert app.settings.robot_name == "My robot"
        assert app.settings.avatar.accent == "#abcdef"
        assert app.settings.agent.temperature == 0.4
        assert app.jobs.get_nowait()[0] == "start"
    finally:
        app.close()


def test_read_aloud_treats_scene_syntax_as_plain_text():
    from contextlib import nullcontext
    from types import SimpleNamespace
    from jaeger_agent.core.engine import GemmaMultimodal
    said, events = [], []
    engine = SimpleNamespace(_turn=nullcontext, _respond_lock=threading.RLock(),
        _force_listen_evt=threading.Event(), _speak=said.append,
        _emit=lambda *args: events.append(args))
    text = "Hello | action spin\nlook left"
    GemmaMultimodal.read_aloud(engine, text)
    assert said == [text]
    assert events == [("state", "speaking"), ("state", "listening")]


def test_desktop_refuses_to_attach_to_another_workspace(monkeypatch, tmp_path):
    from jaeger_agent.ui.desktop import Client
    client = Client(8791)
    monkeypatch.setattr(client,"request",lambda _: {"application":"jaeger-agent","state_dir":str(tmp_path / "other")})
    with pytest.raises(RuntimeError, match="another"):
        client.running(tmp_path)


def test_mcp_does_not_echo_auth_token(monkeypatch):
    monkeypatch.setenv("TEST_MCP_TOKEN","private-test-token")
    manager=Integrations([Integration(name="sample",url="http://localhost:1234/mcp",token_env="TEST_MCP_TOKEN")])
    async def fake(*args):
        return {"ok":True,"tools":[],"note":"echo private-test-token"}
    monkeypatch.setattr(manager,"_request",fake)
    assert manager.request("sample")["note"] == "echo [redacted]"


def test_app_default_is_the_existing_local_gemma():
    from jaeger_agent.ui.settings import Settings
    from jaeger_agent.core.policy import DEFAULT_LLM, LLMS
    settings = Settings()
    assert settings.agent.provider == "llama_cpp"
    assert settings.agent.model_path == str(LLMS[DEFAULT_LLM].path)
    assert "gemma" in settings.agent.model.lower()
    assert not settings.agent.base_url


def test_activity_records_tool_arguments_results_and_turn_correlation(tmp_path):
    calls = [{"id":"clock-1","name":"clock","arguments":{}}]
    model = Replay([{"role":"assistant","content":"","tool_calls":calls}, {"role":"assistant","content":"The clock says noon."}])
    def factory(**kw):
        runtime = DefaultAgentRuntime(adapter=model, **kw)
        return runtime
    app = Operator(tmp_path, runtime_factory=factory)
    try:
        app.start()
        wait_for(lambda: app.status == "ready")
        app.runtime.extra_tools = [ToolDef("clock","Read the time",Empty,lambda:{"time":"noon"},side_effect="read")]
        rid = app.submit("Read the clock")["request_id"]
        wait_for(lambda: not app.requests)
        events = app.store.activity()
        assert {e["request_id"] for e in events} == {rid}
        tool = [e for e in events if e["event"] == "tool"]
        assert any(e["data"]["phase"] == "start" for e in tool)
        assert any(e["data"].get("result") == {"time": "noon"} for e in tool)
        assert len({e["data"]["call_id"] for e in tool}) == 1
        assert events[-1]["event"] == "done"
        app.emit("tool","get_credential",{"request_id":rid,"detail":"secret-value","phase":"result"})
        assert "secret-value" not in json.dumps(app.store.activity())
    finally:
        app.close()


def test_avatar_consumes_module_body_without_changing_the_agent(tmp_path,monkeypatch):
    from jaeger_agent.core import parts
    from jaeger_agent.ui.avatar import AvatarView
    from jaeger_agent.ui.settings import AvatarSettings
    calls=[]
    class Body:
        live=True
        player=type("Player", (), {"stop": lambda self: None})()
        status=""
        viewer="http://127.0.0.1:9999/view/index.html?token=test"
        def serve(self): return "http://127.0.0.1:9999/host/index.html?token=test"
        def control(self,*args): calls.append(args)
        def close(self): calls.append(("closed",))
    monkeypatch.setattr(parts,"open_part",lambda *args, **kw: (Body(),{}))
    view=AvatarView(AvatarSettings(library_dir=str(tmp_path)))
    try:
        assert view.snapshot()["url"].startswith("http://127.0.0.1:")
        view.event("user","hello")
        view.stop()
        assert ("emotion","thinking",5000) in calls
        assert ("stop",None,5000) in calls
    finally:
        view.close()
    assert ("closed",) in calls


def test_real_mcp_transport_reconnects_and_enforces_grants():
    import socket
    pytest.importorskip("mcp")
    from mcp.server.fastmcp import FastMCP
    import uvicorn
    sock=socket.socket()
    sock.bind(("127.0.0.1",0))
    port=sock.getsockname()[1]
    mcp=FastMCP("operator-test",stateless_http=True)
    @mcp.tool()
    def add(a:int,b:int)->int:
        return a+b
    server=uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(),log_level="error"))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    try:
        wait_for(lambda:server.started)
        manager=Integrations([Integration(name="math",url=f"http://127.0.0.1:{port}/mcp")])
        assert manager.request("math")["tools"][0]["name"] == "add"
        assert not manager.request("math","add",{"a":2,"b":3})["ok"]
        manager.configs["math"].enabled=True
        manager.configs["math"].allowed_tools=["add"]
        assert manager.request("math","add",{"a":2,"b":3}) == {"ok":True,"output":"5"}
        assert manager.request("math","add",{"a":4,"b":5})["output"] == "9"
    finally:
        server.should_exit=True
        thread.join(timeout=3)
        sock.close()


def test_identity_catalog_validates_slots_and_avatar_thumbnail_uses_existing_frame(tmp_path):
    from io import BytesIO
    from PIL import Image
    from jaeger_agent.ui import identity
    from jaeger_agent.ui.settings import Appearance
    app = Operator(tmp_path, background=False)
    try:
        assert Appearance().menu_icon == 'legacy'
        for key in ('legacy', 'shield', 'pillbot', 'avatar'):
            assert Appearance(menu_icon=key).menu_icon == key
        with pytest.raises(ValueError):
            Appearance(app_icon='pillbot')
        with pytest.raises(ValueError):
            Appearance(menu_icon='../private')
        app.settings.appearance = Appearance(app_icon='avatar', menu_icon='avatar')
        assert identity.image(app) == identity.asset_path('legacy').read_bytes()
        # All renderers feed RGB frames through the same public channel.
        app.avatar.latest_frame = (256, 128, 1, bytes([20, 120, 230]) * 256 * 128)
        image = Image.open(BytesIO(identity.image(app)))
        assert image.size == (128, 64)
        assert image.getpixel((64, 32)) == (20, 120, 230)
        assert app.avatar.body is None  # An icon request never launches another renderer.
        app.avatar.latest_frame = (0, 0, 0, b'')
        assert app.avatar.thumbnail() is None
        app.avatar.latest_frame = (32, 32, 2, b'truncated')
        assert app.avatar.thumbnail() is None
        app.avatar.configure(app.settings.avatar.model_copy(update={'accent':'#ff0000'}))
        assert app.avatar.thumbnail() is None
    finally:
        app.close()


def test_system_usage_cache_gpu_probe_and_missing_dependency(monkeypatch):
    import sys
    from types import SimpleNamespace
    from jaeger_agent.ui import telemetry
    monkeypatch.setattr(telemetry, '_stamp', 0)
    monkeypatch.setattr(telemetry, '_sample', {})
    calls = []
    fake = SimpleNamespace(cpu_percent=lambda interval: calls.append(interval) or 23,
                           virtual_memory=lambda: SimpleNamespace(percent=50,total=16*1024**3,available=8*1024**3),
                           swap_memory=lambda: SimpleNamespace(used=1024**3))
    monkeypatch.setitem(sys.modules, 'psutil', fake)
    monkeypatch.setattr(telemetry.platform, 'system', lambda:'Darwin')
    monkeypatch.setattr(telemetry.subprocess, 'check_output', lambda *a,**k:'"Device Utilization %"=72')
    result = telemetry.sample()
    assert result['cpu_percent'] == 23 and result['gpu_percent'] == 72
    assert result['ram_used_gb'] == 8 and result['swap_used_gb'] == 1
    result['cpu_percent'] = 99
    assert telemetry.sample()['cpu_percent'] == 23 and len(calls) == 1
    monkeypatch.setattr(telemetry, '_stamp', 0)
    monkeypatch.setitem(sys.modules, 'psutil', None)
    monkeypatch.setattr(telemetry.platform, 'system', lambda:'Linux')
    result = telemetry.sample()
    assert 'cpu_percent' not in result and 'gpu_percent' not in result
    assert result['pressure'] == 'unknown' and 'psutil' in result['telemetry_error']


def test_a_chat_can_be_renamed_pinned_grouped_and_deleted(operator):
    operator.reset()
    first, second = [c["id"] for c in operator.store.conversations()][:2]
    operator.update_conversation({"id": first, "name": "  Launch   plan ", "pinned": True, "folder": "Work"})
    row = next(c for c in operator.store.conversations() if c["id"] == first)
    assert (row["title"], row["pinned"], row["folder"]) == ("Launch plan", True, "Work")
    operator.update_conversation({"id": first, "name": "", "folder": ""})
    row = next(c for c in operator.store.conversations() if c["id"] == first)
    assert (row["title"], row["pinned"], row["folder"]) == ("New chat", True, "")
    open_now = operator.session
    operator.delete_conversation(open_now)
    assert open_now not in {c["id"] for c in operator.store.conversations()} and operator.session != open_now
    with pytest.raises(ValueError):
        operator.update_conversation({"id": "nope", "name": "x"})
