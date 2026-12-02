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
        limit = 1900 if cfg.transport == "discord" else 4000
        for offset in range(0, len(text), limit):
            if cancel.is_set() or app.closed:
                app.store.task(rid, "operator", task["task"], "interrupted", "Reply interrupted")
                return
            current = app.integrations.configs.get(cfg.name)
            if not current or not allowed(current, message):
                raise ValueError("Reply cancelled because the connection or sender grant changed")
            args = {"channel": message["chat"], "text": text[offset:offset + limit]}
            if cfg.transport == "discord" and message["direct"]:
                args.update(channel=message["user"], recipient_kind="user")
            if cfg.transport == "telegram" and message.get("topic"):
                args["topic"] = message["topic"]
            response = app.integrations.request(cfg.name, "send_message", args)
            if not response.get("ok"):
                raise ValueError("Reply delivery failed; no automatic retry. " + response.get("error", ""))


def finished(app, task):
    if task and task["kind"] == "channel":
        app.channels.store.update(task["work_id"], task["status"],
                                  error=task["result"] if task["status"] != "completed" else "")
