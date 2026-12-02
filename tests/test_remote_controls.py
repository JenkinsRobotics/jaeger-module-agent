"""Sender-bound controls and durable delivery, with no real network messages."""
import threading
import time

import pytest
from jaeger_os.core.safety.permissions import PermissionRequest, PermissionTier

from jaeger_agent.core.runtime_store import TASK_CONTEXT
from jaeger_agent.ui.channel_service import connection_key
from jaeger_agent.ui.channel_delivery import drain, stage
from jaeger_agent.core.channel_store import ChannelStore
import test_native_messaging as messaging
from test_native_messaging import config, install, incoming

app = messaging.app


def queued(app, **config_patch):
    cfg = config(**config_patch)
    install(app, cfg)
    app.channels.accept(cfg, connection_key(cfg), incoming())
    app.channels.dispatch()
    return cfg, app.store.tasks()[0]


def command(app, cfg, text, **patch):
    app.channels.accept(cfg, connection_key(cfg), incoming(id=str(time.time_ns()), text=text, **patch))


def test_remote_cancel_cannot_stop_other_sender_and_targets_correct_session(app):
    cfg, task = queued(app)
    cfg.allowed_users.append('43')
    interrupted = []
    app.runtime.interrupt = lambda **kw: interrupted.append(kw['session_key'])
    app.current_request = task['id']
    command(app, cfg, '/cancel ' + task['id'], user='43')
    assert not app.requests[task['id']].is_set()
    command(app, cfg, '/cancel ' + task['id'])
    assert app.requests[task['id']].is_set()
    assert interrupted == [task['session']]


def test_remote_approval_is_once_and_bound_to_sender_chat_topic(app):
    cfg, task = queued(app, remote_tools=True, remote_approvals=True)
    cfg.allowed_users.append('43')
    answered = []
    def wait():
        token = TASK_CONTEXT.set(task)
        try:
            answered.append(app.approvals.confirm(PermissionRequest(PermissionTier.EXTERNAL_EFFECT, 'test', 'write', 'One action')))
        finally:
            TASK_CONTEXT.reset(token)
    thread = threading.Thread(target=wait)
    thread.start()
    for _ in range(100):
        if app.approvals.listing():
            break
        time.sleep(.01)
    ident = app.approvals.listing()[0]['id']
    assert app.channels.store.outbox.rows()[0]['purpose'] == 'approval'
    command(app, cfg, '/approve ' + ident, user='43')
    command(app, cfg, '/approve ' + ident, topic='different')
    assert thread.is_alive()
    command(app, cfg, '/approve ' + ident)
    thread.join(1)
    assert answered == [True]
    command(app, cfg, '/approve ' + ident)
    assert not app.approvals.listing()


def test_approval_opt_in_is_not_implied_by_remote_tools(app):
    cfg, task = queued(app, remote_tools=True)
    app.approvals.pending['a'] = {'row': {'id':'a', 'request_id':task['id'], 'expires_at':time.time()+30, 'summary':'send', 'operation':'send'},
                                  'event':threading.Event(), 'approved':False}
    command(app, cfg, '/approve a')
    assert not app.approvals.pending['a']['approved']


def test_control_commands_never_become_model_prompts_and_dedup(app):
    cfg = config()
    install(app, cfg)
    message = incoming(text='/status')
    app.channels.accept(cfg, connection_key(cfg), message)
    app.channels.accept(cfg, connection_key(cfg), message)
    assert not app.channels.store.pending()
    assert not app.channels.dispatch()
    assert len(app.channels.store.outbox.rows()) == 1


def test_outbox_crash_holds_uncertain_sends_and_retries_without_model(app):
    cfg = config()
    install(app, cfg)
    message = {**incoming(), 'connection_key': connection_key(cfg)}
    stage(app, 'reply', cfg, message, 'Saved result')
    assert app.channels.store.outbox.claim('reply:0')
    reopened = ChannelStore(app.layout.memory_dir / 'channels.sqlite3')
    assert reopened.outbox.rows()[0]['status'] == 'uncertain'
    sends = []
    app.integrations.request = lambda *a: sends.append(a) or {'ok':True}
    drain(app)
    assert not sends
    app.channels.store.outbox.retry('reply:0')
    drain(app)
    drain(app)
    assert len(sends) == 1
    assert app.channels.store.outbox.rows()[0]['status'] == 'sent'
    reopened.close()


def test_pending_delivery_rechecks_grants_and_expiry(app):
    cfg = config()
    install(app, cfg)
    message = {**incoming(), 'connection_key': connection_key(cfg)}
    stage(app, 'notice', cfg, message, 'Expired', purpose='approval', expires=time.time()-1)
    stage(app, 'reply', cfg, message, 'No longer allowed')
    cfg.allowed_users.clear()
    app.integrations.request = lambda *a: pytest.fail('Must not send after revocation')
    drain(app)
    assert {r['status'] for r in app.channels.store.outbox.rows()} == {'cancelled'}


def test_stop_pauses_replies_but_status_commands_still_work(app):
    cfg, task = queued(app)
    message = {**incoming(), 'connection_key': connection_key(cfg)}
    stage(app, task['id'], cfg, message, 'Saved answer')
    app.stop()
    command(app, cfg, '/status')
    sends = []
    app.integrations.request = lambda *args: sends.append(args) or {'ok':True}
    drain(app)
    assert len(sends) == 1 and 'Saved answer' not in str(sends)
    assert any(r['status'] == 'pending' and r['purpose'] == 'reply' for r in app.channels.store.outbox.rows())
