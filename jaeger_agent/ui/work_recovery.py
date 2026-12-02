"""Explicit, once-only continuation in a new conversation with saved evidence."""
import uuid
from ..core.work_checkpoints import recovered_messages
from .operator_state import BusyError


RECOVERABLE = {'primary', 'scheduled', 'helper_followup'}


def inspect(app, ident):
    task = app.store.task_by_id(ident)
    if not task:
        raise ValueError('Task not found')
    checkpoint = app.store.checkpoints.get(ident)
    return {**checkpoint, 'task': task,
            'can_continue': task['status'] in {'failed', 'interrupted', 'incomplete'}
            and bool(task['session']) and task['kind'] in RECOVERABLE and not checkpoint['continued_by']}


def resume(app, ident, review=''):
    if not isinstance(review, str) or len(review) > 4000:
        raise ValueError('Review notes must be at most 4000 characters')
    with app.lock:
        details = inspect(app, ident)
        if not details['can_continue']:
            raise ValueError('This task cannot be continued here or already has a continuation')
        if app.requests or app.store.tasks(active=True) or app.status != 'ready':
            raise BusyError('Wait until all work has stopped before continuing an interrupted task')
        if details['uncertain'] and not review.strip():
            raise ValueError('Review uncertain actions and describe what actually happened before continuing')
        old = details['task']
        if old['goal_id'] and app.store.goal(old['goal_id'])['status'] in {'paused', 'completed'}:
            raise ValueError('Reopen this goal before continuing its work')
        # Fresh history prevents rewinding or mixing subsequent user turns.
        session = 'recovery-' + ident
        app.store.save(session, recovered_messages(details))
        app.store.add_conversation(session)
        app.store.update_conversation(session, name='Continue: ' + old['task'][:80])
        text = ('Continue the interrupted task using the saved transcript. Verify current state; '
                'do not repeat completed or uncertain effects without checking. Report remaining blockers.\n'
                f'Original task: {old["task"][:10000]}\nPrevious outcome: {old["result"][:1000]}\n'
                f'Operator review: {review or "No outstanding tool calls in the saved checkpoint."}')
        from .operator_jobs import submit
        request_id = uuid.uuid4().hex
        app.store.checkpoints.link(ident, request_id, review)
        try:
            result = submit(app, text, task_session=session, goal_id=old['goal_id'],
                            work_id=old['work_id'], work_source=old['work_source'], request_id=request_id)
        except Exception:
            with app.store._lock, app.store.db:
                app.store.db.execute('DELETE FROM continuations WHERE original=?', (ident,))
            raise
        if old['work_source'].startswith('board'):
            card = app.work_board.board.get(old['work_id'])
            if card and card.request_id == ident:
                app.work_board.board.update(card.id, request_id=result['request_id'], session=session,
                                            attempts=card.attempts+1, review_required=False)
                app.work_board.board.move(card.id, 'in_progress')
        app.emit('work')
        return {**result, 'session': session}
