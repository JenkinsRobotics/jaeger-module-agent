"""Parent follow-ups and artifact review, using the primary queue and receipts."""
import json
import uuid

from ..core.worker_workspace import WorkerWorkspace


def artifact(app, ident, publish=False, review_token=""):
    task = app.store.task_by_id(ident)
    if not task or task['kind'] != 'helper':
        raise ValueError('Helper not found')
    if task['status'] in {'queued', 'running'}:
        raise ValueError('Wait until the helper stops before reviewing its files')
    workspace = WorkerWorkspace(app.root / 'workers', ident)
    if not workspace.files.exists():
        return {'files': [], 'published': False, 'boundary': 'Research helper; no private files.'}
    if publish:
        if not app.settings.agent.tools_enabled or app.settings.agent.read_only_tools:
            raise ValueError('Local writes are disabled')
        return workspace.publish(app.layout.workspace_dir, review_token)
    return workspace.review()


def dispatch(app):
    if not app.settings.agent.helper_auto_followup:
        return None
    for row in app.store.helper_returns.pending():
        context = json.loads(row['context'])
        parent = app.store.task_by_id(context.get('id', ''))
        child = app.store.task_by_id(row['helper'])
        if not parent or not child or parent['status'] in {'queued', 'running'} or child['status'] in {'queued', 'running'}:
            continue
        # One automatic synthesis turn per originating task. Remote, cancelled
        # and recursive follow-ups remain visible for explicit review.
        if parent['status'] != 'completed' or context.get('kind') not in {'primary', 'scheduled'}:
            continue
        if parent['goal_id'] and app.store.goal(parent['goal_id'])['status'] != 'active':
            continue
        siblings = [r for r in app.store.helper_returns.pending() if r['parent'] == row['parent']
                    and json.loads(r['context']).get('id') == parent['id']]
        ident = uuid.uuid4().hex
        for sibling in siblings:
            app.store.helper_returns.claim(sibling['helper'], ident)
        text = ('Review completed helper results for your previous task. Summarize evidence and blockers; '
                'do not delegate again in this follow-up. File outputs require review before publishing.\n'
                f'Original task: {parent["task"][:4000]}\n' + '\n'.join(
                    f'Helper {r["helper"]}: {(app.store.task_by_id(r["helper"]) or {}).get("result", "")[:6000]}'
                    for r in siblings))[:16000]
        from .operator_jobs import submit
        try:
            result = submit(app, text, kind='helper_followup', task_session=parent['session'],
                          goal_id=parent['goal_id'], work_id=parent['work_id'],
                          work_source=parent['work_source'], request_id=ident)
            if parent['work_source'].startswith('board'):
                card = app.work_board.board.get(parent['work_id'])
                if card and card.request_id == parent['id']:
                    app.work_board.board.update(card.id, request_id=ident, review_required=False)
                    app.work_board.board.move(card.id, 'in_progress')
            return result
        except Exception:
            # No silent retry after an uncertain admission; receipt stays inspectable.
            app.store.task(ident, 'operator', text, 'failed', 'Helper follow-up admission failed',
                           session=parent['session'], kind='helper_followup')
            raise
    return None
