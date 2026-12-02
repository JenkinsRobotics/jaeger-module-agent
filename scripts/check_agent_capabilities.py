#!/usr/bin/env python3
"""Opt-in real-model acceptance in a temporary instance. Never operates hardware.

Run with the installed Agent Python from the repository root. Only temporary-instance file
I/O, page reading, schedules and bounded helpers are exposed. Results
are evidence about this run, not a promise of general model reliability.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    os.environ['JAEGER_AGENT_NO_SKILLS'] = '1'
    from jaeger_agent.core.policy import LLMS, DEFAULT_LLM
    from jaeger_agent.ui.service import Operator
    from jaeger_agent.ui import schedules
    from jaeger_agent.memory import memory, sqlite_store
    from jaeger_agent.tools.web import web_fetch
    from jaeger_os.core.tools.tool_registry import get_tools

    report = {'model': str(args.model or LLMS[DEFAULT_LLM].path), 'cases': []}
    def record(name, passed, **details):
        report['cases'].append({'name': name, 'passed': bool(passed), **details})
        args.output.write_text(json.dumps(report, indent=2, default=str))
        print(json.dumps({'case': name, 'passed': bool(passed)}), flush=True)

    def wait(predicate, seconds=180):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            time.sleep(.1)
        raise TimeoutError('Isolated agent did not finish in time')

    with tempfile.TemporaryDirectory(prefix='jaeger-capability-review-') as tmp:
        root = Path(tmp)
        site = root / 'sources'
        site.mkdir()
        (site / 'fixture.html').write_text('<h1>Controlled research fixture</h1><p>The test robot has 17 blue bolts and 24 silver bolts. The inspection code is JA-VERIFIED-41.</p>')
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        app = Operator(root / 'instance')
        try:
            allow = {'web_extract', 'write_file', 'read_file', 'schedule_prompt', 'list_schedules', 'get_time'}
            app.settings.agent = app.settings.agent.model_copy(update={
                'model_path': report['model'], 'model': Path(report['model']).stem,
                'max_iterations': 8, 'max_tokens': 1024, 'ctx': 8192,
                'turn_timeout_s': 150, 'helper_timeout_s': 120, 'helper_workspace_writes': True,
                'disabled_tools': [t.name for t in get_tools() if t.name not in allow],
                'system_prompt': 'You are a robot assistant in an isolated acceptance test. Use tools to perform requested work. Never claim a tool succeeded without evidence. Be concise.'})
            app.settings.voice.enabled = False
            app.settings.avatar.enabled = False
            app.avatar.configure(app.settings.avatar)
            app.start()
            wait(lambda: app.status in {'ready', 'error'})
            if app.status != 'ready':
                raise RuntimeError(app.error)
            record('local_model_start', True)
            url = f'http://127.0.0.1:{server.server_port}/fixture.html'
            def turn(prompt):
                rid = app.submit(prompt)['request_id']
                wait(lambda: rid not in app.requests)
                task = app.store.task_by_id(rid)
                task['tools'] = sorted({e['text'] for e in app.store.activity() if e.get('request_id') == rid and e['event'] == 'tool' and (e.get('data') or {}).get('phase') == 'result'})
                return task
            task = turn(f'Read {url} with web_extract. Calculate the total bolts. Write quality/report.txt with the total and exact inspection code, then read that file back to verify it.')
            file = app.layout.skills_dir / 'quality/report.txt'
            record('research_write_and_readback', task['status'] == 'completed' and {'web_extract', 'write_file', 'read_file'} <= set(task['tools']) and file.exists() and '41' in file.read_text() and 'JA-VERIFIED-41' in file.read_text(), task=task)
            task = turn(f'Use delegate_task to ask a temporary helper to independently read {url} and report the inspection code. Wait for its answer and summarize the result.')
            helpers = [t for t in app.store.tasks() if t.get('kind') == 'helper']
            record('model_created_helper', bool(helpers) and any(t['status'] == 'completed' and 'JA-VERIFIED-41' in t.get('result', '') for t in helpers), task=task, helpers=helpers)
            task = turn('Use delegate_task with mode="build", wait=true and task="Create report.json containing {\"release\": \"1.6\"}. Use worker_check_files to check it." Then use delegate_review for that helper and delegate_publish with the returned review_token. Report the published path. Do not write the file yourself.')
            published = list((app.layout.workspace_dir / 'delegated').glob('*/report.json'))
            record('build_helper_review_and_publish', bool(published) and any(json.loads(p.read_text()).get('release') == '1.6' for p in published), task=task)
            task = turn('Use schedule_prompt to create a one-time task named quality-followup in 5 minutes with prompt: Reply with exactly SCHEDULE-VERIFIED. Then use list_schedules to verify it exists.')
            rows = memory.list_schedules()
            record('model_created_schedule', any(r['name'] == 'quality-followup' for r in rows), task=task)
            # Advance only the isolated fixture's due time; never wait five minutes.
            with sqlite_store.writer() as db:
                db.execute('UPDATE schedules SET next_fire_at = ? WHERE schedule_id = ?', ((datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat(), 'quality-followup'))
            app.settings.automation.enabled = True
            schedules.tick(app)
            wait(lambda: not app.requests)
            dispatched = [t for t in app.store.tasks() if t.get('kind') == 'scheduled']
            record('schedule_executed_primary_queue', any(t['status'] == 'completed' and 'SCHEDULE-VERIFIED' in t.get('result', '') for t in dispatched), tasks=dispatched)
            card = app.work_board.save({'title': 'Write a board deliverable', 'description': 'Use write_file to create workspace/board-check.txt containing exactly BOARD-VERIFIED. Then read_file to verify it.'})
            rid = app.work_board.run(card['id'])['request_id']
            wait(lambda: rid not in app.requests)
            saved = next(c for c in app.work_board.snapshot() if c['id'] == card['id'])
            output = app.layout.workspace_dir / 'board-check.txt'
            record('board_primary_execution_and_review', saved['review_required'] and saved['column'] == 'blocked' and output.exists() and 'BOARD-VERIFIED' in output.read_text(), task=app.store.task_by_id(rid), card=saved)
            goal = app.save_goal({'title': 'Verify a bounded goal step', 'description': 'Read workspace/board-check.txt and report the exact code from it. Do not change the file.', 'status': 'active'})
            app.cadence.enroll(goal['id'], True)
            app.cadence.store.configure({'enabled': True, 'steps_per_goal': 1})
            wait(lambda: bool(app.cadence.store.actions()) and not app.requests)
            cadence = app.cadence.snapshot()
            record('idle_goal_cadence_and_review_limit', len(cadence['actions']) == 1 and cadence['actions'][0]['status'] == 'completed' and 'BOARD-VERIFIED' in cadence['actions'][0]['result'] and not cadence['goals'][goal['id']]['enabled'], cadence=cadence)
            app.cadence.store.configure({'enabled': False})
            fetched = web_fetch('https://docs.python.org/3/library/asyncio-task.html', max_chars=1000)
            record('public_document_fetch', fetched.get('ok') and bool(fetched.get('text')), error=fetched.get('error'))
        finally:
            app.close()
            server.shutdown()
            server.server_close()
    return 0 if all(c['passed'] for c in report['cases']) else 1


if __name__ == '__main__':
    raise SystemExit(main())
