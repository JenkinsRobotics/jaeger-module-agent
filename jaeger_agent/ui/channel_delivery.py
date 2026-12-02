"""Scoped remote replies, progress and approval notices through a durable outbox."""
import json
import time

from ..core.tool_activity import safe


def route(app, request_id):
    if not request_id or not hasattr(app, "channels"):
        return None
    task = app.store.task_by_id(request_id)
    if not task or task['kind'] != 'channel':
        return None
    receipt = app.channels.store.get(task['work_id'])
    if not receipt:
        return None
    cfg = app.integrations.configs.get(receipt['connection'])
    message = json.loads(receipt['payload'])
    from .channel_service import allowed
    return (cfg, message) if cfg and allowed(cfg, message) else None


def stage(app, ident, cfg, message, text, purpose='reply', expires=0):
    limit = 1900 if cfg.transport == 'discord' else 4000
    for index, offset in enumerate(range(0, len(text), limit)):
        app.channels.store.outbox.add(f'{ident}:{index}', cfg.name, message, text[offset:offset+limit], purpose, expires)


def notice(app, request_id, event, text):
    destination = route(app, request_id)
    if destination and destination[0].progress_notifications:
        stage(app, request_id + ':' + event, *destination, text, purpose='progress', expires=time.time()+300)


def approval(app, row):
    destination = route(app, row['request_id'])
    if destination and destination[0].remote_approvals:
        text = (f'Approval {row["id"]}\n{row["operation"]}: {safe(row["summary"], 1000)}\n'
                f'/approve {row["id"]}\n/deny {row["id"]}\nExpires in {max(0, int(row["expires_at"]-time.time()))} seconds.')
        stage(app, row['id'], *destination, text, purpose='approval', expires=row['expires_at'])


def drain(app, prefix=None):
    from .channel_service import allowed
    for row in app.channels.store.outbox.rows(pending=True):
        if prefix is not None and not row['id'].startswith(prefix + ':'):
            continue
        if app.closed:
            return
        if app.channels.paused and row['purpose'] != 'control':
            continue
        ident = row['id'].split(':', 1)[0]
        cancellation = app.requests.get(ident)
        if cancellation and cancellation.is_set():
            app.channels.store.outbox.finish(row['id'], 'cancelled', 'Task cancelled before delivery')
            continue
        if row['purpose'] == 'approval' and not any(a['id'] == ident for a in app.approvals.listing()):
            app.channels.store.outbox.finish(row['id'], 'cancelled', 'Approval already resolved')
            continue
        cfg = app.integrations.configs.get(row['connection'])
        message = json.loads(row['payload'])
        if (not cfg or not allowed(cfg, message) or (row['expires'] and row['expires'] <= time.time())
                or row['purpose'] == 'approval' and not cfg.remote_approvals
                or row['purpose'] == 'progress' and not cfg.progress_notifications):
            app.channels.store.outbox.finish(row['id'], 'cancelled', 'Grant removed or notice expired')
            continue
        if not app.channels.store.outbox.claim(row['id']):
            continue
        args = {'channel': message['chat'], 'text': row['text']}
        if cfg.transport == 'discord' and message['direct']:
            args.update(channel=message['user'], recipient_kind='user')
        if cfg.transport == 'telegram' and message.get('topic'):
            args['topic'] = message['topic']
        try:
            response = app.integrations.request(cfg.name, 'send_message', args)
            if not response.get('ok'):
                raise ValueError(response.get('error') or 'Delivery was not acknowledged')
            app.channels.store.outbox.finish(row['id'], 'sent')
        except Exception as exc:
            app.channels.store.outbox.finish(row['id'], 'uncertain', str(safe(str(exc), 1000)))
        if prefix is None:
            return  # one network operation per listener tick
