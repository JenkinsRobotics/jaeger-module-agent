"""Delivery receipts: claim before sending, never retry ambiguous sends automatically."""
import json
import time


class ChannelOutbox:
    def __init__(self, store):
        self.store = store
        with store.lock, store.db:
            store.db.execute('''CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,
                connection TEXT NOT NULL, payload TEXT NOT NULL, text TEXT NOT NULL,
                purpose TEXT NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                expires REAL NOT NULL DEFAULT 0, created REAL NOT NULL)''')
            store.db.execute("UPDATE outbox SET status='uncertain',error='Restarted during delivery; check the conversation before retrying' WHERE status='sending'")

    def add(self, ident, connection, message, text, purpose, expires=0):
        with self.store.lock, self.store.db:
            self.store.db.execute('INSERT OR IGNORE INTO outbox(id,connection,payload,text,purpose,status,expires,created) VALUES (?,?,?,?,?,\'pending\',?,?)',
                                  (ident, connection, json.dumps(message), text, purpose, expires, time.time()))

    def rows(self, connection=None, pending=False):
        with self.store.lock:
            order = "CASE purpose WHEN 'approval' THEN 0 WHEN 'control' THEN 1 ELSE 2 END, created ASC" if pending else 'created DESC'
            return [dict(r) for r in self.store.db.execute(f'''SELECT * FROM outbox
                WHERE (? IS NULL OR connection=?) AND (?=0 OR status='pending') ORDER BY {order} LIMIT 100''',
                (connection, connection, int(pending)))]

    def claim(self, ident):
        with self.store.lock, self.store.db:
            return self.store.db.execute("UPDATE outbox SET status='sending' WHERE id=? AND status='pending'", (ident,)).rowcount == 1

    def finish(self, ident, status, error=''):
        with self.store.lock, self.store.db:
            self.store.db.execute('UPDATE outbox SET status=?,error=? WHERE id=?', (status, error, ident))

    def retry(self, ident):
        with self.store.lock, self.store.db:
            if not self.store.db.execute("UPDATE outbox SET status='pending',error='' WHERE id=? AND status='uncertain' AND purpose='reply'", (ident,)).rowcount:
                raise ValueError('Only uncertain reply deliveries can be retried')
