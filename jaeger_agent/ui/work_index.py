"""One read model over work stores; source records remain authoritative."""

from datetime import datetime
import time


def timestamp(value):
    if isinstance(value, (int, float)):
        return value
    try:
        return datetime.fromisoformat(value).timestamp() if value else None
    except (ValueError, TypeError):
        return None


def category(task):
    if task["kind"] == "helper":
        return "helpers"
    if task["kind"] == "deepthink":
        return "deepthink"
    if task["kind"] == "scheduled" or task.get("work_source") == "schedule":
        return "scheduled"
    if task["kind"] == "channel":
        return "messaging"
    if task["kind"] == "voice":
        return "voice"
    if task.get("work_source", "").startswith("board"):
        return "board"
    if task.get("goal_id"):
        return "goals"
    if task["kind"] in {"scene", "cue", "read"}:
        return "scripted"
    return "chat"


def task_column(task):
    return {
        "queued": "ready",
        "running": "in_progress",
        "completed": "done",
        "steered": "done",
    }.get(task["status"], "blocked")


def item(key, title, **fields):
    return dict(
        id=key,
        title=title,
        description="",
        column="backlog",
        priority="med",
        source="",
        category="",
        created_by="",
        tags=[],
        notes="",
        result="",
        goal_id="",
        request_id="",
        session="",
        due_at=None,
        review_required=False,
        updated_at=0,
        attempts=0,
        readonly=True,
        target="tasks",
        **fields,
    )


class WorkIndex:
    def __init__(self, app):
        self.app = app

    def snapshot(self):
        from .schedules import listing

        app = self.app
        with app.lock:
            cards = app.work_board.snapshot()
            tasks = list(
                {
                    t["id"]: t for t in [*app.store.tasks(limit=500), *app.store.tasks(active=True)]
                }.values()
            )
            by_id = {t["id"]: t for t in tasks}
            linked = {c["request_id"] for c in cards if c["request_id"]}
            items = []
            for card in cards:
                receipt = by_id.get(card["request_id"]) or app.store.task_by_id(card["request_id"])
                items.append(
                    {
                        **card,
                        "category": "deepthink" if card["source"] == "deepthink" else "board",
                        "readonly": False,
                        "target": "proposals" if card["source"] == "deepthink" else "board",
                        "receipt": receipt,
                    }
                )
            for goal in app.store.goals(limit=-1):
                children = [t for t in tasks if t["goal_id"] == goal["id"]]
                latest = max(children, key=lambda t: t["created"], default=None)
                active = any(t["status"] in {"queued", "running"} for t in children)
                column = {"completed": "done", "paused": "blocked", "planned": "backlog"}.get(
                    goal["status"], "in_progress" if active else "ready"
                )
                row = item("goal:" + goal["id"], goal["title"])
                row.update(
                    source="goal",
                    category="goals",
                    target="goals",
                    goal_id=goal["id"],
                    description=goal["description"],
                    column=column,
                    updated_at=goal["updated"],
                    notes=f"{len(children)} recent runs · Goal is {goal['status']}",
                    receipt=latest,
                )
                items.append(row)
            for schedule in listing():
                children = [
                    t
                    for t in tasks
                    if t.get("work_source") == "schedule" and t.get("work_id") == schedule["name"]
                ]
                latest = max(children, key=lambda t: t["created"], default=None)
                due = timestamp(schedule["next_run_at"])
                column = (
                    "blocked"
                    if schedule["status"] == "paused"
                    else "done"
                    if schedule["status"] in {"done", "cancelled"}
                    else "ready"
                    if due and due <= time.time()
                    else "backlog"
                )
                if latest and latest["status"] in {"queued", "running"}:
                    column = task_column(latest)
                row = item("schedule:" + schedule["name"], schedule["name"])
                row.update(
                    source="schedule",
                    category="scheduled",
                    target="scheduled",
                    column=column,
                    description=schedule["prompt"],
                    due_at=due,
                    updated_at=timestamp(schedule["created_at"]) or 0,
                    notes=f"Schedule {schedule['status']} · {schedule['cron']}. Dispatch is not completion.",
                    receipt=latest,
                )
                items.append(row)
            for task in tasks:
                if task["id"] in linked:
                    continue
                # Previous attempts stay in task history; a card is represented once.
                if (
                    task.get("work_id")
                    and task.get("work_source") in {"board", "board-auto", "deepthink"}
                    and any(c["id"] == task["work_id"] for c in cards)
                ):
                    continue
                row = item(
                    "task:" + task["id"], (task["task"].splitlines() or ["Untitled task"])[0][:200]
                )
                row.update(
                    source=task["kind"],
                    category=category(task),
                    column=task_column(task),
                    description=task["task"],
                    result=task["result"],
                    goal_id=task["goal_id"],
                    request_id=task["id"],
                    session=task["session"],
                    updated_at=task["updated"],
                    attempts=1,
                    receipt=task,
                )
                items.append(row)
            return items

    def overview(self):
        rows = self.snapshot()
        pending = [r for r in rows if r["column"] != "done"]
        return {
            "counts": {
                c: sum(r["column"] == c for r in rows)
                for c in ("backlog", "ready", "in_progress", "blocked", "done")
            },
            "items": [
                {k: r[k] for k in ("id", "title", "column", "category", "goal_id")}
                for r in pending[:80]
            ],
            "pending_count": len(pending),
            "scope": "All goals, cards and schedules; active and 500 recent run receipts",
        }
