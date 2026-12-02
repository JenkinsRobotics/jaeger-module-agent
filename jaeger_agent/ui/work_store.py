"""Persist cadence policy and receipts separately from model transcripts."""

from __future__ import annotations

import json
import sqlite3
import threading


DEFAULTS = {"enabled": False, "cooldown_s": 900, "max_actions_per_hour": 4, "steps_per_goal": 3, "dispatch_ready": False}


class WorkStore:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS policy(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS goals(id TEXT PRIMARY KEY, enabled INTEGER NOT NULL,
                steps INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS actions(request_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL,
                created REAL NOT NULL, source TEXT NOT NULL);
        """)
        self.db.commit()

    def config(self):
        with self.lock:
            return {
                **DEFAULTS,
                **{
                    r["key"]: json.loads(r["value"])
                    for r in self.db.execute("SELECT * FROM policy")
                },
            }

    def configure(self, values):
        if not isinstance(values, dict) or set(values) - DEFAULTS.keys():
            raise ValueError("Unknown cadence setting")
        for key, value in values.items():
            if key in {"enabled", "dispatch_ready"}:
                if type(value) is not bool:
                    raise ValueError("Enabled must be true or false")
            else:
                lo, hi = {
                    "cooldown_s": (60, 86400),
                    "max_actions_per_hour": (1, 12),
                    "steps_per_goal": (1, 10),
                }[key]
                if type(value) is not int or not lo <= value <= hi:
                    raise ValueError(f"{key} must be an integer from {lo} to {hi}")
        with self.lock, self.db:
            for key, value in values.items():
                self.db.execute(
                    "INSERT OR REPLACE INTO policy VALUES (?,?)", (key, json.dumps(value))
                )
        return self.config()

    def goals(self):
        with self.lock:
            return {r["id"]: dict(r) for r in self.db.execute("SELECT * FROM goals")}

    def enroll(self, goal_id, enabled):
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO goals VALUES (?,?,0,'') ON CONFLICT(id) DO UPDATE SET enabled=?,steps=0,reason=''",
                (goal_id, int(enabled), int(enabled)),
            )

    def hold(self, goal_id, reason):
        with self.lock, self.db:
            self.db.execute("UPDATE goals SET enabled=0,reason=? WHERE id=?", (reason, goal_id))

    def record(self, request_id, goal_id, now, source):
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO actions VALUES (?,?,?,?)", (request_id, goal_id, now, source)
            )
            self.db.execute("UPDATE goals SET steps=steps+1 WHERE id=?", (goal_id,))

    def actions(self):
        with self.lock:
            return [
                dict(r)
                for r in self.db.execute("SELECT * FROM actions ORDER BY created DESC LIMIT 500")
            ]

    def close(self):
        with self.lock:
            self.db.close()
