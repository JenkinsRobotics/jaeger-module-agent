"""Durable operator history and helper receipts; interrupted work is never replayed."""
from __future__ import annotations

import json
from contextvars import ContextVar
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

TASK_CONTEXT = ContextVar("jaeger_task_context", default=None)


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
            CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS operator_state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS goals(id TEXT PRIMARY KEY, title TEXT NOT NULL,
                description TEXT NOT NULL, status TEXT NOT NULL, created REAL, updated REAL);
        """)
        have = {row[1] for row in self.db.execute("PRAGMA table_info(conversations)")}
        for column in ("name TEXT", "pinned INTEGER NOT NULL DEFAULT 0", "folder TEXT"):   # a person's own name, pin and group for a chat
            if column.split()[0] not in have:
                self.db.execute(f"ALTER TABLE conversations ADD COLUMN {column}")
        task_columns = {row[1] for row in self.db.execute("PRAGMA table_info(tasks)")}
        for column in ("kind TEXT NOT NULL DEFAULT ''", "session TEXT NOT NULL DEFAULT ''",
                       "goal_id TEXT NOT NULL DEFAULT ''", "parent_task TEXT NOT NULL DEFAULT ''",
                       "work_id TEXT NOT NULL DEFAULT ''", "work_source TEXT NOT NULL DEFAULT ''",
                       "started_at REAL", "finished_at REAL"):
            if column.split()[0] not in task_columns:
                self.db.execute(f"ALTER TABLE tasks ADD COLUMN {column}")
        self.db.execute("UPDATE tasks SET kind=CASE WHEN parent='operator' THEN 'primary' ELSE 'helper' END WHERE kind=''")
        if 'request_id' not in {r[1] for r in self.db.execute('PRAGMA table_info(turns)')}:
            self.db.execute("ALTER TABLE turns ADD COLUMN request_id TEXT NOT NULL DEFAULT ''")
        self.db.execute('CREATE INDEX IF NOT EXISTS task_updated ON tasks(updated)')
        self.db.commit()
        from .work_checkpoints import WorkCheckpoints
        self.checkpoints = WorkCheckpoints(self)
        from .helper_returns import HelperReturns
        self.helper_returns = HelperReturns(self)

    def recover_tasks(self):
        with self._lock, self.db:
            self.db.execute("UPDATE tasks SET status='interrupted', result=?, updated=?, finished_at=? WHERE status IN ('queued','running')",
                            ('Runtime restarted; task was not replayed.', time.time(), time.time()))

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
            self.db.execute("INSERT INTO turns(session,user,answer,outcome,error,created,request_id) VALUES (?,?,?,?,?,?,?)",
                            (session, user, answer, outcome, error, time.time(), (TASK_CONTEXT.get() or {}).get('id', '')))

    def history(self, session: str, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self.db.execute("SELECT * FROM turns WHERE session=? ORDER BY id DESC LIMIT ?", (session, max(1, min(limit, 500)))).fetchall()
            return [dict(r) for r in reversed(rows)]

    def link_voice_turn(self, session, request_id):
        """Voice events can originate outside the worker's task context."""
        with self._lock, self.db:
            task = self.task_by_id(request_id)
            if task:
                self.db.execute("""UPDATE turns SET request_id=? WHERE id=(
                    SELECT MAX(id) FROM turns WHERE session=? AND request_id='' AND created>=?)""",
                    (request_id, session, task['created']))

    def export_conversations(self, session: str | None = None):
        """Export all operator turns, without the UI's 500-row paging limit."""
        with self._lock:
            return [{**dict(row), "turns": [dict(turn) for turn in self.db.execute(
                "SELECT * FROM turns WHERE session=? ORDER BY id", (row["id"],)).fetchall()]}
                for row in self.db.execute("SELECT * FROM conversations WHERE (? IS NULL OR id=?) ORDER BY created",
                                           (session, session)).fetchall()]

    def add_conversation(self, session: str):
        with self._lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO conversations(id, created) VALUES (?,?)", (session, time.time()))

    def conversations(self) -> list[dict]:
        """Only Operator conversations; helper/internal runtime sessions stay private."""
        with self._lock:
            rows = self.db.execute("""SELECT c.id, c.created, c.pinned, c.folder,
                COALESCE(c.name, (SELECT user FROM turns WHERE session=c.id ORDER BY id LIMIT 1)) AS title,
                COALESCE((SELECT MAX(created) FROM turns WHERE session=c.id),c.created) AS updated,
                (SELECT COUNT(*) FROM turns WHERE session=c.id) AS turns
                FROM conversations c ORDER BY updated DESC LIMIT 500""").fetchall()
            return [{**dict(r), "pinned": bool(r['pinned']), "folder": r['folder'] or "",
                     "title": " ".join((r['title'] or 'New chat').split())[:100]} for r in rows]

    def update_conversation(self, session: str, *, name=None, pinned=None, folder=None):
        """A person's name, pin or group for a chat. An empty name or group clears it."""
        changes = {"name": None if name is None else " ".join(str(name).split())[:100] or None,
                   "pinned": None if pinned is None else int(bool(pinned)),
                   "folder": None if folder is None else " ".join(str(folder).split())[:60] or None}
        given = {"name": name, "pinned": pinned, "folder": folder}
        with self._lock, self.db:
            if not self.db.execute("SELECT 1 FROM conversations WHERE id=?", (session,)).fetchone():
                raise ValueError("Conversation not found")
            for column, value in changes.items():
                if given[column] is not None:
                    self.db.execute(f"UPDATE conversations SET {column}=? WHERE id=?", (value, session))

    def delete_conversation(self, session: str):
        """The chat with its turns and its saved context. It cannot be undone."""
        with self._lock, self.db:
            if not self.db.execute("DELETE FROM conversations WHERE id=?", (session,)).rowcount:
                raise ValueError("Conversation not found")
            self.db.execute("DELETE FROM turns WHERE session=?", (session,))
            self.db.execute("DELETE FROM transcripts WHERE session=?", (session,))
            self.db.execute("DELETE FROM activity WHERE json_extract(event, '$.session')=?", (session,))
            self.db.execute("DELETE FROM checkpoints WHERE request IN (SELECT id FROM tasks WHERE session=?)", (session,))
            self.db.execute("DELETE FROM continuations WHERE original IN (SELECT id FROM tasks WHERE session=?)", (session,))
            self.db.execute("DELETE FROM helper_returns WHERE parent=?", (session,))
            self.db.execute("UPDATE tasks SET session='' WHERE session=?", (session,))

    def active_conversation(self, session=None):
        with self._lock, self.db:
            if session is not None:
                if not self.db.execute("SELECT 1 FROM conversations WHERE id=?", (session,)).fetchone():
                    raise ValueError("Conversation not found")
                self.db.execute("INSERT OR REPLACE INTO operator_state VALUES ('active_conversation',?)", (session,))
            row = self.db.execute("SELECT value FROM operator_state WHERE key='active_conversation'").fetchone()
            return row[0] if row else 'robot'

    def task(self, task_id: str, parent: str, task: str, status: str, result: str = "", *,
             kind: str = "", session: str = "", goal_id: str = "", work_id: str = "", work_source: str = ""):
        now = time.time()
        context = TASK_CONTEXT.get() or {}
        kind = kind or ("primary" if parent == "operator" else "helper")
        session = session or (parent if kind == "helper" else context.get("session", ""))
        goal_id = goal_id or context.get("goal_id", "")
        parent_task = context.get("id", "") if kind == "helper" else ""
        with self._lock, self.db:
            started = now if status == 'running' else None
            finished = now if status not in {'queued', 'running'} else None
            self.db.execute("""INSERT INTO tasks(id,parent,task,status,result,created,updated,kind,session,goal_id,parent_task,work_id,work_source,started_at,finished_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE
                SET status=excluded.status,result=excluded.result,updated=excluded.updated,
                    started_at=COALESCE(tasks.started_at,excluded.started_at),
                    finished_at=COALESCE(tasks.finished_at,excluded.finished_at)""",
                            (task_id, parent, task, status, result, now, now, kind, session, goal_id, parent_task,
                             work_id, work_source, started, finished))

    def task_by_id(self, task_id):
        with self._lock:
            row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            return dict(row) if row else None

    def edit_queued_task(self, task_id, session, text):
        with self._lock, self.db:
            return self.db.execute(
                "UPDATE tasks SET task=?,updated=? WHERE id=? AND session=? AND status='queued'",
                (text, time.time(), task_id, session)).rowcount == 1

    def goals(self, *, limit=500):
        with self._lock:
            return [dict(row) for row in self.db.execute("SELECT * FROM goals ORDER BY updated DESC LIMIT ?", (limit,))]

    def goal(self, goal_id):
        with self._lock:
            row = self.db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
            if not row:
                raise ValueError("Goal not found")
            return dict(row)

    def save_goal(self, goal_id, title, description, status):
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
            raise ValueError("A goal needs a title of 1–200 characters")
        if not isinstance(description, str) or len(description) > 8000:
            raise ValueError("Goal notes must be at most 8000 characters")
        if status not in {"planned", "active", "paused", "completed"}:
            raise ValueError("Unknown goal status")
        now = time.time()
        with self._lock, self.db:
            self.db.execute("""INSERT INTO goals VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE
                SET title=excluded.title,description=excluded.description,status=excluded.status,updated=excluded.updated""",
                (goal_id, title.strip(), description, status, now, now))
        return self.goal(goal_id)

    def tasks(self, parent: str | None = None, *, goal_id=None, active=False, kind=None, limit=100, since=None) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM tasks"
            params, conditions = [], []
            if parent is not None:
                conditions.append("parent=?")
                params.append(parent)
            if goal_id is not None:
                conditions.append("goal_id=?")
                params.append(goal_id)
            if kind is not None:
                conditions.append("kind=?")
                params.append(kind)
            if active:
                conditions.append("status IN ('queued','running')")
            if since is not None:
                conditions.append("updated>=?")
                params.append(since)
            if conditions:
                sql += " WHERE " + " AND ".join(conditions)
            # Active work must never disappear behind the history display limit.
            sql += " ORDER BY created DESC"
            if not active:
                sql += " LIMIT ?"
                params.append(limit)
            return [dict(r) for r in self.db.execute(sql, params)]

    def activity(self, event=None, *, session=None, request=None):
        with self._lock, self.db:
            if event is not None:
                self.db.execute("INSERT INTO activity(request,event) VALUES (?,?)", (event.get("request_id", ""), json.dumps(event, default=str)))
                self.db.execute("DELETE FROM activity WHERE id < (SELECT MAX(id) - 4000 FROM activity)")
                return
            if request is not None:
                rows = self.db.execute("SELECT event FROM activity WHERE request=? ORDER BY id", (request,)).fetchall()
                return [json.loads(row[0]) for row in rows]
            where = " WHERE COALESCE(json_extract(event, '$.session'), 'robot')=?" if session is not None else ""
            rows = self.db.execute("SELECT event FROM activity" + where + " ORDER BY id DESC LIMIT 500",
                                   (session,) if session is not None else ()).fetchall()
            return [json.loads(row[0]) for row in reversed(rows)]

    def close(self):
        with self._lock:
            self.db.close()
