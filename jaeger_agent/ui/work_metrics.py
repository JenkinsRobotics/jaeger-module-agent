"""Observed agent utilization, kept separate from transcripts and inference.

This is the operator's requested OEE adaptation: availability × productive
utilization × execution quality. It is not an ideal-cycle manufacturing OEE.
Unobserved application/sleep gaps are never invented as uptime or downtime.
"""

from collections import Counter
import sqlite3
import threading
import time

from .work_index import category
from .work_cadence import idle_reason
from .work_status import current_work


class WorkMetrics:
    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            app.layout.memory_dir / "work-metrics.sqlite3", check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS intervals(id INTEGER PRIMARY KEY, start REAL, end REAL,
                state TEXT, category TEXT, reason TEXT);
            CREATE INDEX IF NOT EXISTS interval_end ON intervals(end);
            CREATE TABLE IF NOT EXISTS reviews(request_id TEXT PRIMARY KEY, accepted INTEGER, updated REAL);
        """)
        self.db.commit()
        self.previous = None
        self.row_id = None
        self.thread = None
        self.stopped = threading.Event()
        self.closed = False

    def start(self):
        if self.thread or self.stopped.is_set():
            return
        self.sample()
        self.thread = threading.Thread(
            target=self._observe, name="jaeger-work-metrics", daemon=True
        )
        self.thread.start()

    def _observe(self):
        while not self.stopped.wait(2):
            self.sample()

    def sample(self, now=None):
        if self.stopped.is_set():
            return
        app = self.app
        with app.lock, self.lock:
            now = time.time() if now is None else now
            if self.stopped.is_set():
                return
            available = app.runtime is not None and app.status in {"ready", "working"}
            approvals = app.approvals.listing()
            state = (
                "busy"
                if available and app.status == "working" and not approvals
                else "idle"
                if available
                else "unavailable"
            )
            task = app.store.task_by_id(app.current_request)
            group = (
                category(task)
                if task
                else "voice"
                if app.current_request.startswith("voice-")
                else "other"
            )
            reason = (
                "Waiting for tool approval"
                if approvals
                else ""
                if state == "busy"
                else idle_reason(app) or "Waiting for work, budgets or review"
            )
            if self.closed:
                return
            if self.previous:
                then, old_state, old_group, old_reason = self.previous
                # A suspended machine or stalled process is an unobserved gap.
                if 0 < now - then <= 10:
                    if self.row_id:
                        self.db.execute("UPDATE intervals SET end=? WHERE id=?", (now, self.row_id))
                    else:
                        self.row_id = self.db.execute(
                            "INSERT INTO intervals(start,end,state,category,reason) VALUES (?,?,?,?,?)",
                            (then, now, old_state, old_group, old_reason),
                        ).lastrowid
                else:
                    self.row_id = None
                if (state, group, reason) != (old_state, old_group, old_reason):
                    self.row_id = None
            self.previous = (now, state, group, reason)
            self.db.execute("DELETE FROM intervals WHERE end<?", (now - 31 * 86400,))
            self.db.commit()

    def review(self, request_id, accepted):
        if type(accepted) is not bool:
            raise ValueError("Accepted must be true or false")
        task = self.app.store.task_by_id(request_id)
        if not task or task["status"] in {"queued", "running", "steered"}:
            raise ValueError("Review a finished task")
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO reviews VALUES (?,?,?)",
                (request_id, int(accepted), time.time()),
            )
        return {"ok": True}

    def reviews(self):
        with self.lock:
            return {
                r["request_id"]: bool(r["accepted"])
                for r in self.db.execute("SELECT * FROM reviews")
            }

    def snapshot(self, hours=24, now=None):
        if type(hours) not in {int, float} or hours not in {1, 24, 168}:
            raise ValueError("Choose 1, 24 or 168 hours")
        now = time.time() if now is None else now
        cutoff = now - hours * 3600
        with self.lock:
            intervals = [
                dict(r) for r in self.db.execute("SELECT * FROM intervals WHERE end>=?", (cutoff,))
            ]
            reviews = self.reviews()
        totals, groups, reasons = Counter(), Counter(), Counter()
        for row in intervals:
            seconds = max(0, min(now, row["end"]) - max(cutoff, row["start"]))
            totals[row["state"]] += seconds
            if row["state"] == "busy":
                groups[row["category"]] += seconds
            else:
                reasons[row["reason"]] += seconds
        tasks = list(
            {
                t["id"]: t
                for t in [
                    *self.app.store.tasks(limit=-1, since=cutoff),
                    *self.app.store.tasks(active=True),
                ]
            }.values()
        )
        finished = [
            t
            for t in tasks
            if t.get("finished_at")
            and cutoff <= t["finished_at"] <= now
            and t["status"] != "steered"
            and t["kind"] != "helper"
        ]
        good = sum(reviews.get(t["id"], t["status"] == "completed") for t in finished)
        observed = sum(totals.values())
        available = totals["busy"] + totals["idle"]
        availability = available / observed if observed else None
        performance = totals["busy"] / available if available else None
        quality = good / len(finished) if finished else None
        score = (
            availability * performance * quality
            if all(v is not None for v in (availability, performance, quality))
            else None
        )
        categories = []
        for key in sorted(set(groups) | {category(t) for t in tasks}):
            rows = [
                t
                for t in tasks
                if category(t) == key
                and t.get("finished_at")
                and cutoff <= t["finished_at"] <= now
                and t["status"] != "steered"
            ]
            categories.append(
                {
                    "category": key,
                    "productive_s": round(groups[key], 1),
                    "finished": len(rows),
                    "successful": sum(
                        reviews.get(t["id"], t["status"] == "completed") for t in rows
                    ),
                    "active": sum(
                        t["status"] in {"queued", "running"} and category(t) == key for t in tasks
                    ),
                }
            )
        return {
            "current": current_work(self.app),
            "hours": hours,
            "observed_s": round(observed, 1),
            "available_s": round(available, 1),
            "productive_s": round(totals["busy"], 1),
            "idle_s": round(totals["idle"], 1),
            "unavailable_s": round(totals["unavailable"], 1),
            "availability": availability,
            "performance": performance,
            "quality": quality,
            "oee": score,
            "finished": len(finished),
            "successful": good,
            "reviewed": sum(t["id"] in reviews for t in finished),
            "categories": categories,
            "waiting": [
                {"reason": key, "seconds": round(value, 1)} for key, value in reasons.most_common()
            ],
            "basis": "Observed app time only. Quality uses execution outcomes unless reviewed. Helper runs are shown separately and do not double-count the primary score.",
        }

    def close(self):
        self.sample()
        self.stopped.set()
        if self.thread:
            self.thread.join(timeout=3)
        with self.lock:
            if not self.closed:
                self.closed = True
                self.db.close()
