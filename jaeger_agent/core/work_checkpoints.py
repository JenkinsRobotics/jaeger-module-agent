"""Durable turn checkpoints and continuation links, independent of activity retention."""
import json
import time


class WorkCheckpoints:
    def __init__(self, store):
        self.store = store
        with store._lock, store.db:
            store.db.executescript('''
                CREATE TABLE IF NOT EXISTS checkpoints(request TEXT PRIMARY KEY,
                    messages TEXT NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS continuations(original TEXT PRIMARY KEY,
                    request TEXT NOT NULL, review TEXT NOT NULL);
            ''')

    def save(self, request, messages):
        if not request:
            return
        with self.store._lock, self.store.db:
            self.store.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?,?)',
                                  (request, json.dumps(messages), time.time()))

    def get(self, request):
        with self.store._lock:
            row = self.store.db.execute('SELECT * FROM checkpoints WHERE request=?', (request,)).fetchone()
            link = self.store.db.execute('SELECT request FROM continuations WHERE original=?', (request,)).fetchone()
        messages = json.loads(row['messages']) if row else []
        # Conservatively treat every unanswered call as uncertain, even if the
        # process died before dispatch. A receipt is not proof of no side effect.
        pending, calls, answered = {}, {}, set()
        for message in messages:
            for call in message.get('tool_calls') or []:
                calls[call['id']] = call
                pending[call['id']] = call
            if message.get('role') == 'tool':
                ident = message.get('tool_call_id')
                answered.add(ident)
                detail = str(message.get('content', '')).lower()
                if any(word in detail for word in ('interrupted', 'outcome unknown', 'cancelled', 'timed out')):
                    if ident in calls:
                        pending[ident] = calls[ident]
                else:
                    pending.pop(ident, None)
        return {'messages': messages, 'updated': row['updated'] if row else None,
                'uncertain': list(pending.values()), 'unanswered': [c for key, c in pending.items() if key not in answered], 'continued_by': link[0] if link else ''}

    def link(self, original, request, review):
        with self.store._lock, self.store.db:
            self.store.db.execute('INSERT INTO continuations VALUES (?,?,?)', (original, request, review))


def recovered_messages(checkpoint):
    messages = list(checkpoint['messages'])
    for call in checkpoint['unanswered']:
        messages.append({'role': 'tool', 'tool_call_id': call['id'], 'name': call['name'],
                         'content': 'Execution outcome unknown after interruption. Inspect actual state before repeating this action.'})
    return messages
