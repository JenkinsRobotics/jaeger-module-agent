"""Durable operator history and helper receipts; interrupted work is never replayed."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class RuntimeStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, request TEXT, event TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS transcripts(session TEXT PRIMARY KEY, messages TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, session TEXT, user TEXT,
                answer TEXT, outcome TEXT, error TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, parent TEXT, task TEXT,
                status TEXT, result TEXT, created REAL, updated REAL);
        """)
        self.db.commit()

    def recover_tasks(self):
        with self._lock, self.db:
            self.db.execute("UPDATE tasks SET status='interrupted', result=?, updated=? WHERE status IN ('queued','running')",
                            ('Runtime restarted; task was not replayed.', time.time()))

    def load(self, session: str) -> list:
        with self._lock:
            row = self.db.execute("SELECT messages FROM transcripts WHERE session=?", (session,)).fetchone()
            return json.loads(row[0]) if row else []

    def save(self, session: str, messages: list):
        with self._lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO transcripts VALUES (?,?)", (session, json.dumps(messages)))

    def reset(self, session: str):
        with self._lock, self.db:
            self.db.execute("DELETE FROM transcripts WHERE session=?", (session,))

    def record(self, session: str, user: str, answer: str, outcome: str, error: str | None = None):
        with self._lock, self.db:
            self.db.execute("INSERT INTO turns(session,user,answer,outcome,error,created) VALUES (?,?,?,?,?,?)",
                            (session, user, answer, outcome, error, time.time()))

    def history(self, session: str, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM turns WHERE session=? ORDER BY id DESC LIMIT ?", (session, max(1, min(limit, 500)))).fetchall()
            return [dict(r) for r in reversed(rows)]

    def task(self, task_id: str, parent: str, task: str, status: str, result: str = ""):
        now = time.time()
        with self._lock, self.db:
            self.db.execute("""INSERT INTO tasks VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE
                SET status=excluded.status,result=excluded.result,updated=excluded.updated""",
                            (task_id, parent, task, status, result, now, now))

    def tasks(self, parent: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM tasks"
            params = ()
            if parent is not None:
                sql += " WHERE parent=?"
                params = (parent,)
            return [dict(r) for r in self.db.execute(sql + " ORDER BY created DESC LIMIT 100", params)]

    def activity(self, event=None):
        with self._lock, self.db:
            if event is not None:
                self.db.execute("INSERT INTO activity(request,event) VALUES (?,?)", (event.get("request_id", ""), json.dumps(event, default=str)))
                self.db.execute("DELETE FROM activity WHERE id < (SELECT MAX(id) - 4000 FROM activity)")
                return
            rows = self.db.execute("SELECT event FROM activity ORDER BY id DESC LIMIT 500").fetchall()
            return [json.loads(row[0]) for row in reversed(rows)]

    def close(self):
        with self._lock:
            self.db.close()
