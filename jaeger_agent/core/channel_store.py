"""Durable inbound receipts and Telegram cursors, separate from conversations."""
import json
import sqlite3
import threading
import time


class ChannelStore:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, connection TEXT,
                payload TEXT, status TEXT, request_id TEXT DEFAULT '', error TEXT DEFAULT '', created REAL);
            CREATE TABLE IF NOT EXISTS cursors(id TEXT PRIMARY KEY, value INTEGER);
        """)
        with self.db:
            self.db.execute("UPDATE inbox SET status='interrupted', error='App restarted; request was not replayed' WHERE status IN ('queued','running','control')")

        from .channel_outbox import ChannelOutbox
        self.outbox = ChannelOutbox(self)

    def recent(self, connection):
        with self.lock:
            return [dict(r) for r in self.db.execute('SELECT * FROM inbox WHERE connection=? ORDER BY created DESC LIMIT 200', (connection,))]

    def accept(self, key, connection, message):
        with self.lock, self.db:
            if self.db.execute("SELECT 1 FROM inbox WHERE id=?", (key,)).fetchone():
                return True
            if self.db.execute("SELECT COUNT(*) FROM inbox WHERE status='pending'").fetchone()[0] >= 256:
                return False
            self.db.execute("INSERT INTO inbox(id,connection,payload,status,created) VALUES (?,?,?,'pending',?)",
                            (key, connection, json.dumps(message), time.time()))
            return True

    def pending(self):
        with self.lock:
            return [dict(row) for row in self.db.execute("SELECT * FROM inbox WHERE status='pending' ORDER BY created LIMIT 16")]

    def get(self, key):
        with self.lock:
            row = self.db.execute("SELECT * FROM inbox WHERE id=?", (key,)).fetchone()
            return dict(row) if row else None

    def update(self, key, status, *, request_id='', error=''):
        with self.lock, self.db:
            self.db.execute("UPDATE inbox SET status=?, request_id=CASE WHEN ?='' THEN request_id ELSE ? END, error=? WHERE id=?",
                            (status, request_id, request_id, error, key))

    def cursor(self, key, value=None):
        with self.lock, self.db:
            if value is not None:
                self.db.execute("INSERT OR REPLACE INTO cursors VALUES (?,?)", (key, value))
            row = self.db.execute("SELECT value FROM cursors WHERE id=?", (key,)).fetchone()
            return row[0] if row else 0

    def summary(self, connection):
        with self.lock:
            counts = dict(self.db.execute("SELECT status,COUNT(*) FROM inbox WHERE connection=? GROUP BY status", (connection,)))
            latest = self.db.execute("SELECT status,error,created,request_id FROM inbox WHERE connection=? ORDER BY created DESC LIMIT 1", (connection,)).fetchone()
            return {"counts": counts, "latest": dict(latest) if latest else None}

    def close(self):
        with self.lock:
            self.db.close()
