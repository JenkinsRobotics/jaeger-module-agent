"""Desktop scheduling on the existing primary queue and memory schedule store."""
from datetime import datetime, timezone
import uuid

from ..memory import memory, sqlite_store


def listing():
    rows = sqlite_store.connection().execute(
        "SELECT * FROM schedules ORDER BY created_at DESC, id DESC").fetchall()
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
    if status not in {"active", "paused", "cancelled", "done"}:
        raise ValueError("Choose active, paused, cancelled or done")
    with sqlite_store.writer() as db:
        row = db.execute("SELECT * FROM schedules WHERE schedule_id = ?", (values.get("name"),)).fetchone()
        if row is None:
            raise ValueError("Schedule not found")
        if status == "active" and row["status"] in {"done", "cancelled"}:
            raise ValueError("Edit the schedule with a new time to run it again")
        db.execute("UPDATE schedules SET status = ? WHERE schedule_id = ?", (status, row["schedule_id"]))
    return {"ok": True}


def fired(row):
    """What the agent is sent when a schedule fires. The name is what lets it,
    or the person reading the chat, close this schedule afterwards."""
    return f"[Scheduled: {row['name']}] {row['prompt']}"


def annotate(app, turns):
    """Mark the chat turns a schedule started, so the chat can offer Done and Pause."""
    fired_by = {t["id"]: t["work_id"] for t in app.store.tasks(kind="scheduled", limit=500) if t.get("work_source") == "schedule"}
    if not fired_by:
        return turns
    rows = {row["name"]: row for row in listing()}
    out = []
    for turn in turns:
        row = rows.get(fired_by.get(turn.get("request_id")))
        out.append({**turn, "schedule": {"name": row["name"], "status": row["status"], "repeats": row["cron"] != "@once"}} if row else turn)
    return out


def tick(app):
    # Run on the primary worker, never a second model thread. Claim only what
    # can be queued; stopped/busy agents leave due schedules pending.
    with app.lock:
        if (app.closed or not app.settings.automation.enabled or app.status != "ready"
                or app.requests or getattr(getattr(app.runtime, "helpers", None), "active", None)
                or app.dictation.busy or app.microphone is not None
                or getattr(app.engine, "scene_status", {}).get("waiting")):
            return
        claimed_at = datetime.now(timezone.utc).replace(microsecond=0)
        rows = memory.claim_due_schedules(now=claimed_at, limit=1)
        for row in rows:
            try:
                result = app.submit(fired(row), kind="scheduled", work_id=row['name'], work_source='schedule')
            except Exception:
                # Restore this claim only; a concurrent edit/cancel must win.
                with sqlite_store.writer() as db:
                    db.execute(
                        "UPDATE schedules SET status = 'active', next_fire_at = ?, last_fired_at = ? "
                        "WHERE schedule_id = ? AND last_fired_at = ? AND prompt = ? "
                        "AND cron = ? AND status IN ('active', 'done')",
                        (row["next_run_at"], row["last_run_at"], row["name"], claimed_at.isoformat(),
                         row["prompt"], row["cron"]))
                raise
            app.emit("scheduled", row["name"], result)
            return result
