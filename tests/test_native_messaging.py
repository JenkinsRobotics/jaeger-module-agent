"""Telegram/Discord wire contracts and the single-worker inbound path. No live sends."""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from jaeger_os.core.safety.permissions import AllowAllProvider, PermissionPolicy, use_policy

from jaeger_agent.core import telegram_transport, messaging_transport
from jaeger_agent.core.channel_receivers import TelegramReceiver
from jaeger_agent.core.host_services import use_services
from jaeger_agent.core.integrations import Integration, Integrations
from jaeger_agent.core.runtime import DefaultAgentRuntime
from jaeger_agent.ui.channel_service import connection_key
from jaeger_agent.ui.service import Operator
from jaeger_agent.tools.messaging import send_message


def config(transport="telegram", **patch):
    return Integration.model_validate(dict(name=transport, transport=transport, token_env="TEST_BOT_TOKEN",
        allowed_users=["42"], allowed_channels=["123"], enabled=True,
        allowed_tools=["send_message"], receive_messages=True, **patch))


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("JAEGER_AGENT_NO_SKILLS", "1")
    monkeypatch.setenv("TEST_BOT_TOKEN", "test-private-token")
    # No receiver can connect to the network in these tests.
    app = Operator(tmp_path, background=False)
    monkeypatch.setattr(app.channels, "start", lambda: None)
    app.status = "ready"
    app.runtime = SimpleNamespace(helpers=None, interrupt=lambda **_: None, close=lambda: None)
    yield app
    app.runtime = None
    app.close()


def install(app, cfg):
    app.settings.integrations = [cfg]
    app.integrations = Integrations([cfg])


def incoming(**patch):
    return {"id": "10", "chat": "123", "user": "42", "text": "Hello", "direct": True,
            "at": time.time(), "topic": "", **patch}


def test_telegram_identity_send_scope_and_secret_redaction(monkeypatch):
    monkeypatch.setenv("TEST_BOT_TOKEN", "test-private-token")
    calls = []
    def http(method, url, **kw):
        calls.append((method, url, kw))
        data = {"id": 7, "username": "example_bot"} if url.endswith("/getMe") else {"message_id": 8}
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True, "result": data})
    monkeypatch.setattr(telegram_transport.requests, "request", http)
    cfg = config()
    manager = Integrations([cfg])
    assert manager.request(cfg.name)["account"] == "example_bot"
    assert len(calls) == 1 and calls[0][1].endswith("/getMe")
    assert not calls[0][2]["allow_redirects"]
    result = manager.request(cfg.name, "send_message", {"channel": "123", "text": "Notification"})
    assert result["output"]["message_id"] == "8"
    assert calls[-1][2]["json"] == {"chat_id": "123", "text": "Notification"}
    assert not manager.request(cfg.name, "send_message", {"channel": "999", "text": "No"})["ok"]
    assert len(calls) == 2
    def fail(*a, **kw):
        raise telegram_transport.requests.ConnectionError("https://api.telegram.org/bottest-private-token/sendMessage")
    monkeypatch.setattr(telegram_transport.requests, "request", fail)
    assert "test-private-token" not in json.dumps(manager.request(cfg.name))


def test_discord_explicit_user_grant_opens_dm_without_mentions(monkeypatch):
    monkeypatch.setenv("TEST_BOT_TOKEN", "test-private-token")
    calls = []
    def http(method, url, **kw):
        calls.append((url, kw))
        return SimpleNamespace(status_code=200, json=lambda: {"id": "987"})
    monkeypatch.setattr(messaging_transport.requests, "request", http)
    cfg = config("discord")
    result = Integrations([cfg]).request("discord", "send_message", {"channel": "42", "recipient_kind": "user", "text": "hello"})
    assert result["ok"] and len(calls) == 2
    assert calls[0][0].endswith("/users/@me/channels")
    assert calls[1][0].endswith("/channels/987/messages")
    assert calls[1][1]["json"]["allowed_mentions"] == {"parse": []}


def test_notification_tool_uses_host_connection_without_jaeger_ai(app, monkeypatch):
    cfg = config()
    install(app, cfg)
    calls = []
    monkeypatch.setattr(app.integrations, "request", lambda *a: calls.append(a) or {"ok": True, "output": {"sent": True}})
    with use_services({"integrations": lambda: app.integrations}), use_policy(PermissionPolicy(confirmation=AllowAllProvider())):
        assert send_message("telegram", "123", "hello")["sent"]
        assert not send_message("telegram", "999", "no")["sent"]
    assert len(calls) == 1
    assert "send_message" in {tool.name for tool in app.integrations.tools()}


@pytest.mark.parametrize("transport", ["telegram", "discord"])
def test_incoming_runs_existing_worker_with_isolated_history_and_reply(app, transport):
    cfg = config(transport)
    install(app, cfg)
    desktop = app.session
    key = connection_key(cfg)
    assert app.channels.accept(cfg, key, incoming())
    assert app.channels.accept(cfg, key, incoming())  # replay is acknowledged, not duplicated
    app.channels.accept(cfg, key, incoming(id="11", user="99"))
    assert len(app.channels.store.pending()) == 1
    assert app.channels.dispatch()
    task = app.store.tasks()[0]
    assert task["session"] != desktop and task["kind"] == "channel"
    assert app.work_index.snapshot()[0]["category"] == "messaging"
    turns, replies = [], []
    def turn(text, **kw):
        turns.append((text, kw))
        return SimpleNamespace(text="Reply", outcome="completed", error="")
    app.runtime.run_turn = turn
    app.integrations.request = lambda *a: replies.append(a) or {"ok": True}
    app.jobs.put(None)
    app._work()
    assert len(turns) == len(replies) == 1
    assert turns[0][1]["session_key"] == task["session"]
    assert app.session == desktop
    assert app.channels.store.get(task["work_id"])["status"] == "completed"
    assert all(e["session"] == task["session"] for e in app.events if e["event"] in {"user", "assistant"})
    assert not app.channels.store.pending()


def test_pending_survives_restart_but_started_work_is_not_replayed(app):
    from jaeger_agent.core.channel_store import ChannelStore
    store = app.channels.store
    store.accept("pending", "telegram", incoming())
    store.accept("started", "telegram", incoming())
    store.update("started", "running")
    other = ChannelStore(app.layout.memory_dir / "channels.sqlite3")
    try:
        assert [r["id"] for r in other.pending()] == ["pending"]
        assert other.get("started")["status"] == "interrupted"
    finally:
        other.close()


def test_token_rotation_or_removed_user_never_routes_old_work_to_new_bot(app, monkeypatch):
    cfg = config()
    install(app, cfg)
    app.channels.accept(cfg, connection_key(cfg), incoming())
    monkeypatch.setenv("TEST_BOT_TOKEN", "different-bot-token")
    assert not app.channels.dispatch()
    assert not app.channels.store.pending()
    assert app.channels.snapshot(cfg)["counts"]["cancelled"] == 1


def test_remote_tools_require_task_approval_and_chat_has_no_tools(app):
    from jaeger_agent.ui import channel_work
    cfg = config(remote_tools=True)
    install(app, cfg)
    app.channels.accept(cfg, connection_key(cfg), incoming())
    app.channels.dispatch()
    task = app.store.tasks()[0]
    app.approvals.confirm = lambda request: False
    app.runtime.run_turn = lambda *a, **kw: pytest.fail("Denied remote task ran")
    channel_work.run(app, task["id"], threading.Event())
    assert app.store.task_by_id(task["id"])["status"] == "interrupted"
    app.channels.sessions["telegram:chat"] = False
    app.channels.sessions["telegram:review"] = True
    tools = [SimpleNamespace(name=name) for name in ("read_file", "certify_admin", "get_credential")]
    assert app.channels.filter_tools("telegram:chat", tools) == []
    assert [t.name for t in app.channels.filter_tools("telegram:review", tools)] == ["read_file"]
    assert app.channels.filter_tools("desktop", tools) == tools


def test_runtime_applies_session_filter_even_without_integrations(monkeypatch):
    from jaeger_os.core.tools import tool_registry
    tool = SimpleNamespace(name="read_file", side_effect="read", beta=False)
    monkeypatch.setattr(tool_registry, "get_tools", lambda: [tool])
    runtime = SimpleNamespace(config=SimpleNamespace(tools_enabled=True, read_only_tools=False, disabled_tools=[]),
        extra_tools=[], helpers=None, host_services={"session_tools": lambda session, tools: [] if session == "remote" else tools})
    agent = SimpleNamespace()
    DefaultAgentRuntime._configure_tools(runtime, "remote", agent)
    assert agent._all_tools == [] and agent._dispatch_by_name == {} and agent._tools_filter_locked
    DefaultAgentRuntime._configure_tools(runtime, "desktop", agent)
    assert agent._all_tools == [tool]


def test_telegram_cursor_advances_only_after_persistence_and_conflict_is_clear(app, monkeypatch):
    from jaeger_agent.core import channel_receivers
    cfg = config()
    install(app, cfg)
    receiver = TelegramReceiver(cfg, "cursor", app.channels.store, lambda _: False, lambda *_: None)
    msg = {"update_id": 7, "message": {"date": int(time.time()), "text": "Hi", "chat": {"id": 123}, "from": {"id": 42}}}
    monkeypatch.setattr(channel_receivers, "call", lambda *a, **kw: {"ok": True, "result": [msg]})
    with pytest.raises(ValueError, match="queue is full"):
        receiver.poll()
    assert app.channels.store.cursor("cursor") == 0
    receiver.accept = lambda _: True
    receiver.poll()
    assert app.channels.store.cursor("cursor") == 8
    monkeypatch.setattr(telegram_transport.requests, "request", lambda *a, **kw: SimpleNamespace(status_code=409))
    assert "another poller or webhook" in telegram_transport.call(cfg, "getUpdates")["error"]


def test_two_way_requires_explicit_recipient_and_reply_grants():
    base = config().model_dump()
    for patch in ({"allowed_users": []}, {"allowed_channels": []}, {"allowed_tools": []}, {"transport": "slack", "url": ""}):
        with pytest.raises(ValueError):
            Integration.model_validate({**base, **patch})
    assert not Integration(name="legacy", transport="discord", token_env="BOT").receive_messages


def test_reply_failure_stays_visible_and_is_not_retried(app):
    cfg = config()
    install(app, cfg)
    app.channels.accept(cfg, connection_key(cfg), incoming())
    app.channels.dispatch()
    task = app.store.tasks()[0]
    app.runtime.run_turn = lambda *a, **kw: SimpleNamespace(text="reply", outcome="completed", error="")
    app.integrations.request = lambda *a: {"ok": False, "error": "Network unavailable"}
    app.jobs.put(None)
    app._work()
    receipt = app.channels.store.get(task["work_id"])
    assert receipt["status"] == "failed" and "no automatic retry" in receipt["error"]
    assert not app.channels.store.pending()


def test_stop_interrupts_remote_session_and_explains_pending_work(app):
    cfg = config()
    install(app, cfg)
    app.channels.accept(cfg, connection_key(cfg), incoming())
    app.microphone = object()
    assert app.channels.snapshot(cfg)["waiting_for"] == "Microphone is in use"
    app.microphone = None
    app.channels.dispatch()
    task = app.store.tasks()[0]
    app.current_request = task["id"]
    interrupted = []
    app.runtime.interrupt = lambda **kwargs: interrupted.append(kwargs["session_key"])
    app.stop()
    assert interrupted == [task["session"]] and task["session"] != app.session
    assert app.channels.paused and all(c.is_set() for c in app.requests.values())
    app.current_request = ""


def test_listener_shutdown_waits_for_concurrent_start(app, monkeypatch):
    from jaeger_agent.ui.channel_service import Channels
    channels = app.channels
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    start = threading.Thread.start
    def delayed_start(thread):
        if thread.name == "jaeger-channels":
            entered.set()
            assert release.wait(2)
        return start(thread)
    monkeypatch.setattr(threading.Thread, "start", delayed_start)
    starter = threading.Thread(target=lambda: Channels.start(channels))
    closer = threading.Thread(target=lambda: (channels.close(), stopped.set()))
    starter.start()
    assert entered.wait(2)
    closer.start()
    assert not stopped.wait(.05)
    release.set()
    starter.join(2)
    closer.join(2)
    assert stopped.is_set() and not channels.thread.is_alive()
    old = channels.thread
    Channels.start(channels)
    assert channels.thread is old  # shutdown cannot be followed by a late worker start


def test_discord_gateway_ignores_bots_and_unmentioned_guild_messages(app, monkeypatch):
    import sys
    from jaeger_agent.core.channel_receivers import DiscordReceiver
    cfg = config("discord")
    accepted = []
    class DMChannel:
        id = 123
    class Client:
        user = SimpleNamespace(id=5)
        def __init__(self, **kwargs):
            self.callbacks = {}
        def event(self, fn):
            self.callbacks[fn.__name__] = fn
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def start(self, token):
            await self.callbacks["on_ready"]()
            for bot, channel, mentions in ((True, DMChannel(), []), (False, SimpleNamespace(id=123), []),
                                            (False, DMChannel(), []), (False, SimpleNamespace(id=123), [self.user])):
                await self.callbacks["on_message"](SimpleNamespace(author=SimpleNamespace(id=42, bot=bot),
                    channel=channel, mentions=mentions, content="<@5> hello", id=10,
                    created_at=SimpleNamespace(timestamp=lambda: 1)))
    monkeypatch.setitem(sys.modules, "discord", SimpleNamespace(Client=Client, DMChannel=DMChannel,
                                                               Intents=SimpleNamespace(none=lambda: SimpleNamespace())))
    states = []
    receiver = DiscordReceiver(cfg, "key", app.channels.store, lambda msg: accepted.append(msg) or True,
                               lambda *args: states.append(args))
    receiver.run()
    assert len(accepted) == 2 and all(m["text"] == "hello" for m in accepted)
    assert [m["direct"] for m in accepted] == [True, False]
    assert states == [("Listening", "")]
