"""Desktop scheduling on the existing primary queue and memory schedule store."""
from datetime import datetime, timezone
import uuid

from ..memory import memory, sqlite_store


def listing():
    rows = sqlite_store.connection().execute(
        "SELECT * FROM schedules ORDER BY created_at DESC, id DESC LIMIT 500").fetchall()
    return [{**memory._schedule_row_to_dict(row), "status": row["status"]} for row in rows]


def save(values):
    prompt, name = values.get("prompt"), values.get("name") or ("task-" + uuid.uuid4().hex[:12])
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 12000:
        raise ValueError("Describe the scheduled task using 1–12000 characters")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Use a schedule name with 1–100 characters")
    at, cron = values.get("at"), values.get("cron", "")
    if at:
        moment = datetime.fromisoformat(at).astimezone(timezone.utc)
        if moment <= datetime.now(timezone.utc):
            raise ValueError("Choose a future time")
    return memory.add_schedule(cron, prompt, name, at)


def change(values):
    status = values.get("status")
    if status not in {"active", "paused", "cancelled"}:
        raise ValueError("Choose active, paused or cancelled")
    with sqlite_store.writer() as db:
        row = db.execute("SELECT * FROM schedules WHERE schedule_id = ?", (values.get("name"),)).fetchone()
        if row is None:
            raise ValueError("Schedule not found")
        if status == "active" and row["status"] in {"done", "cancelled"}:
            raise ValueError("Edit the schedule with a new time to run it again")
        db.execute("UPDATE schedules SET status = ? WHERE schedule_id = ?", (status, row["schedule_id"]))
    return {"ok": True}


def tick(app):
    # Run on the primary worker, never a second model thread. Claim only what
    # can be queued; stopped/busy agents leave due schedules pending.
    with app.lock:
        if (app.closed or not app.settings.automation.enabled or app.status != "ready"
                or app.requests or app.dictation.busy or app.microphone is not None
                or getattr(app.engine, "scene_status", {}).get("waiting")):
            return
        rows = memory.claim_due_schedules(limit=1)
        for row in rows:
            result = app.submit(row["prompt"], kind="scheduled")
            app.emit("scheduled", row["name"], result)

