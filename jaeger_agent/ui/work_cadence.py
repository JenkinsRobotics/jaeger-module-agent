"""Bounded, opt-in goal progression on the Operator's existing primary queue."""

from __future__ import annotations

import time

from .operator_state import BusyError
from .work_store import WorkStore


def idle_reason(app):
    if getattr(app, "maintenance", False):
        return "Application update or restart in progress"
    if app.closed or app.status != "ready" or not app.runtime:
        return "Start the agent and wait until it is ready"
    if app.requests or not app.jobs.empty():
        return "Primary agent has queued work"
    if getattr(getattr(app.runtime, "helpers", None), "active", None):
        return "Sub-agents are still working"
    if app.dictation.busy or app.microphone is not None:
        return "Microphone is in use"
    if getattr(app.engine, "scene_status", {}).get("waiting"):
        return "A scripted scene is waiting for a cue"
    return ""


class GoalCadence:
    def __init__(self, app):
        self.app = app
        self.store = WorkStore(app.layout.memory_dir / "work.sqlite3")

    def enroll(self, goal_id, enabled):
        if type(enabled) is not bool:
            raise ValueError("Enabled must be true or false")
        with self.app.lock:
            goal = self.app.store.goal(goal_id)
            if enabled and goal["status"] != "active":
                raise ValueError("Activate this goal before allowing automatic steps")
            self.store.enroll(goal_id, enabled)
        self.app.emit("work")
        return {"ok": True}

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        with self.app.lock:
            config = self.store.config()
            actions = self.store.actions()
            rows = []
            latest = {}
            for action in actions:
                task = self.app.store.task_by_id(action["request_id"])
                row = {
                    **action,
                    "status": (task or {}).get("status", "unavailable"),
                    "result": (task or {}).get("result", ""),
                    "session": (task or {}).get("session", ""),
                }
                latest.setdefault(action["goal_id"], row)
                if len(rows) < 30:
                    rows.append(row)
            for goal_id, policy in self.store.goals().items():
                last = latest.get(goal_id)
                if not policy["enabled"] or (last and last["status"] in {"queued", "running"}):
                    continue
                if last and last["status"] != "completed":
                    self.store.hold(
                        goal_id, f"Last step {last['status']}; review before continuing"
                    )
                elif policy["steps"] >= config["steps_per_goal"]:
                    self.store.hold(goal_id, "Step limit reached; review results before continuing")
            recent = [a for a in actions if a["created"] > now - 3600]
            delay = max(0, (actions[0]["created"] + config["cooldown_s"] - now) if actions else 0)
            if len(recent) >= config["max_actions_per_hour"]:
                delay = max(delay, min(a["created"] for a in recent) + 3600 - now)
            return {
                "config": config,
                "goals": self.store.goals(),
                "actions": rows,
                "actions_last_hour": len(recent),
                "next_eligible_in_s": round(delay),
                "waiting_for": idle_reason(self.app),
            }

    def step(self, *, manual=False, now=None):
        now = time.time() if now is None else now
        with self.app.lock:
            state = self.snapshot(now)
            config = state["config"]
            if not manual and not config["enabled"]:
                return None
            why = state["waiting_for"]
            if state["next_eligible_in_s"] > 0:
                why = "Waiting for the goal cooldown or hourly budget"
            goals = [
                g
                for g in self.app.store.goals(limit=-1)
                if g["status"] == "active" and state["goals"].get(g["id"], {}).get("enabled")
            ]
            if not goals:
                why = "Allow automatic steps for an active goal first"
            if why:
                if manual:
                    raise BusyError(why)
                return None
            actions = self.store.actions()
            last_at = {}
            for action in actions:
                last_at.setdefault(action["goal_id"], action["created"])
            goal = min(goals, key=lambda g: (last_at.get(g["id"], 0), g["created"]))
            previous = next((a for a in state["actions"] if a["goal_id"] == goal["id"]), None)
            prompt = (
                "Take one useful, bounded next step. Check existing workspace results before repeating work. "
                "Report progress and blockers honestly; the user decides when the goal is complete."
            )
            if previous:
                prompt += "\nPrevious step result:\n" + previous["result"][:3000]
            result = self.app.work_on_goal(goal["id"], prompt)
            self.store.record(
                result["request_id"], goal["id"], now, "manual" if manual else "cadence"
            )
            self.app.emit("goal_step", goal["title"], result)
            return result
