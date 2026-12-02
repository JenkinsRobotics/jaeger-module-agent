"""Run accepted channel work on the primary queue; retain delivery outcomes."""
import json

from ..core.cancellation import turn_cancellation
from .channel_service import allowed


def run(app, rid, cancel):
    task = app.store.task_by_id(rid)
    receipt = app.channels.store.get(task["work_id"])
    if not receipt:
        raise ValueError("Incoming message receipt is missing")
    cfg = app.integrations.configs.get(receipt["connection"])
    message = json.loads(receipt["payload"])
    if not cfg or not allowed(cfg, message):
        raise ValueError("Incoming message grant was removed")
    app.channels.store.update(receipt["id"], "running")
    app.status = "working"
    app.store.task(rid, "operator", task["task"], "running")
    app.work_metrics.sample()
    from .channel_delivery import stage, drain, notice
    notice(app, rid, "started", f"Started task {rid}. Use /status or /cancel {rid}.")
    with turn_cancellation(cancel):
        if cfg.remote_tools:
            from jaeger_os.core.safety.permissions import PermissionRequest, PermissionTier
            request = PermissionRequest(PermissionTier.EXTERNAL_EFFECT, "messaging", "remote_task",
                                        f"{cfg.name} · user {message['user']} · chat {message['chat']}: {message['text']}")
            if not app.approvals.confirm(request):
                app.store.task(rid, "operator", task["task"], "interrupted", "Remote task was not approved")
                return
        app.emit("user", task["task"])
        result = app.runtime.run_turn(task["task"], session_key=task["session"])
        app.emit("assistant", result.error or result.text, {"outcome": result.outcome})
        app.store.task(rid, "operator", task["task"], result.outcome, result.error or result.text)
        if cancel.is_set() or result.outcome != "completed":
            return
        # Replies are authorized by the explicit two-way-chat opt-in. Other
        # external tool calls retain the normal desktop permission checks.
        text = result.text.strip()
        if not text:
            raise ValueError("The agent produced no reply")
        stage(app, rid, cfg, message, text)
        drain(app, prefix=rid)
        deliveries = [r for r in app.channels.store.outbox.rows(cfg.name) if r['id'].startswith(rid + ':') and r['purpose'] == 'reply']
        if any(r['status'] != 'sent' for r in deliveries):
            raise ValueError('Reply delivery incomplete; no automatic retry. Inspect delivery receipts before retrying. The saved answer does not need to be generated again.')


def finished(app, task):
    if task and task["kind"] == "channel":
        from .channel_delivery import notice
        notice(app, task["id"], "finished", f'Task {task["id"]}: {task["status"]}')
        app.channels.store.update(task["work_id"], task["status"],
                                  error=task["result"] if task["status"] != "completed" else "")
