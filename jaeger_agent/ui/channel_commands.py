"""Remote controls are scoped to the exact initiating bot, sender, chat and topic."""
import json

from .channel_delivery import stage, route

COMMANDS = {'/status', '/cancel', '/approvals', '/approve', '/deny', '/help'}


def same_origin(a, b):
    return all(a.get(key, '') == b.get(key, '') for key in ('connection_key', 'chat', 'user', 'topic'))


def handle(app, cfg, receipt, message):
    parts = message['text'].split()
    command = parts[0].split('@')[0].lower()
    if command not in COMMANDS:
        return False
    # Atomic receipt claim stops redelivered commands from applying twice.
    with app.channels.store.lock, app.channels.store.db:
        if not app.channels.store.db.execute("UPDATE inbox SET status='control' WHERE id=? AND status='pending'", (receipt,)).rowcount:
            return True
    argument = parts[1] if len(parts) == 2 else ''
    own = []
    for row in app.channels.store.recent(cfg.name):
        if row['request_id'] and same_origin(json.loads(row['payload']), message):
            task = app.store.task_by_id(row['request_id'])
            if task:
                own.append(task)
    own_ids = {t['id'] for t in own}
    approvals = [a for a in app.approvals.listing() if a.get('request_id') in own_ids]
    try:
        if command == '/help':
            text = '/status · /cancel TASK_ID · /approvals · /approve APPROVAL_ID · /deny APPROVAL_ID. Controls apply only to your work in this conversation.'
        elif command == '/status':
            text = '\n'.join(f'{t["id"]} · {t["status"]} · {t["task"][:120]}' for t in own[:8]) or 'No work from you in this conversation.'
        elif command == '/cancel':
            if argument not in own_ids:
                raise ValueError('Choose an exact task ID from /status in this conversation')
            app.cancel_task(argument)
            text = f'Cancellation requested for {argument}'
        elif command == '/approvals':
            text = '\n'.join(f'{a["id"]} · {a["operation"]}: {a["summary"][:600]}' for a in approvals) or 'No pending approvals for your work.'
            if not cfg.remote_approvals:
                text += '\nApprove in the desktop app; remote approvals are disabled.'
        else:
            target = next((a for a in approvals if a['id'] == argument), None)
            destination = route(app, target['request_id']) if target else None
            if not cfg.remote_approvals or not target or not destination or not destination[0].remote_approvals or not same_origin(destination[1], message):
                raise ValueError('Remote approval is disabled, expired or belongs to another conversation')
            app.approvals.decide(argument, command == '/approve')
            text = 'Approved this action.' if command == '/approve' else 'Denied this action.'
        app.channels.store.update(receipt, 'completed')
    except ValueError as exc:
        text = str(exc)
        app.channels.store.update(receipt, 'failed', error=text)
    stage(app, receipt, cfg, message, text, purpose='control')
    return True
