"""Work operations for the one Operator.

The service owns shared state and locks; these routines do not start a second
service or runtime. Calls flow through the existing facade for compatibility.
"""
from __future__ import annotations
import uuid
from .operator_state import BusyError

def work_snapshot(self):
    from .work_status import current_work
    with self.lock:
        recent = self.store.tasks()
        active = self.store.tasks(active=True)
        # Active helpers must remain visible even beyond the recent-history cap.
        tasks = sorted({t["id"]: t for t in [*recent, *active]}.values(), key=lambda t: t["created"], reverse=True)
        helper_tasks = [t for t in tasks if t["kind"] == "helper"]
        return {"state": self.snapshot(), "current": current_work(self), "tasks": tasks, "goals": self.store.goals(limit=-1),
                "helper_counts": {status: sum(t["status"] == status for t in helper_tasks)
                                  for status in ("queued", "running", "completed", "failed", "interrupted", "incomplete")},
                "helpers_enabled": self.settings.agent.helpers_enabled,
                "helper_limit": self.settings.agent.helper_workers,
                "helper_active": len(self.runtime.helpers.active) if self.runtime and self.runtime.helpers else 0}


def save_goal(self, values):
    with self.lock:
        goal_id = values.get("id") or uuid.uuid4().hex
        old = self.store.goal(goal_id) if values.get("id") else {"title": "", "description": "", "status": "planned"}
        status = values.get("status", old["status"])
        active = self.store.tasks(goal_id=goal_id, active=True)
        if status == "completed" and active:
            raise BusyError("Finish or stop this goal's tasks before marking it complete")
        goal = self.store.save_goal(goal_id, values.get("title", old["title"]),
                                    values.get("description", old["description"]), status)
        if status == "paused":
            self.cadence.store.hold(goal_id, "Goal paused")
            for task in active:
                self.cancel_task(task["id"])
    self.emit("work")
    return goal


def work_on_goal(self, goal_id, instruction="", session=None):
    if not isinstance(instruction, str) or len(instruction) > 4000:
        raise ValueError("Work instructions must be at most 4000 characters")
    with self.lock:
        goal = self.store.goal(goal_id)
        if goal["status"] == "completed":
            raise ValueError("Reopen this goal before assigning more work")
        if self.store.tasks(goal_id=goal_id, active=True):
            raise BusyError("This goal already has work in progress")
        text = (f"Work on this goal: {goal['title']}\n{goal['description']}\n\n"
                f"Next task: {instruction.strip() or 'Take the next useful step and report the result and remaining work.'}\n"
                "Save any deliverables under workspace/ using file tools when available. "
                "Report what you actually completed, output file paths, and any blockers.")
        result = self.submit(text, session=session, goal_id=goal_id, work_id=goal_id, work_source='goal')
        self.store.save_goal(goal_id, goal["title"], goal["description"], "active")
    self.emit("work")
    return result


def cancel_task(self, task_id):
    with self.lock:
        task = self.store.task_by_id(task_id)
        if not task:
            raise ValueError("Task not found")
        if task_id in self.requests:
            self.requests[task_id].set()
            if task_id == self.current_request:
                if self.runtime:
                    self.runtime.interrupt(session_key=task.get("session") or self.deepthink.session or self.session)
                if self.engine:
                    self.engine.force_listen()
        if self.runtime and self.runtime.helpers:
            self.runtime.helpers.cancel(task_id=task_id)
            for child in self.store.tasks(active=True):
                if child["parent_task"] == task_id:
                    self.runtime.helpers.cancel(task_id=child["id"])
    self.emit("work")
    return {"ok": True}
