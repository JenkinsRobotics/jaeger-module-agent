"""Desktop approvals. Cancellation and expiry always deny.

An approval covers one action, unless the owner chose "Always allow": that stores a standing rule
(permission_rules.py) which answers the same kind of request from then on, until it is revoked.
"""

import threading
import time
import uuid

from ..core.cancellation import current_cancellation


class Approvals:
    def __init__(self, app, timeout=120):
        self.app, self.timeout = app, timeout
        self.lock = threading.Lock()
        self.pending = {}
        from .permission_rules import PermissionRules
        root = getattr(app, "root", None)
        self.rules = PermissionRules(root) if root else None   # no state directory: every action is asked

    def confirm(self, request):
        if (
            self.app.closed
            or self.app.settings.agent.read_only_tools
            or not self.app.settings.agent.tools_enabled
        ):
            return False
        from . import permission_rules
        if self.rules and self.rules.matches(request):
            return True
        standing = permission_rules.pattern(request) if self.rules else None
        cancel = current_cancellation()
        ident = uuid.uuid4().hex
        from ..core.runtime_store import TASK_CONTEXT
        row = {
            "request_id": (TASK_CONTEXT.get() or {}).get("id", ""),
            "id": ident,
            "operation": request.operation,
            "skill": request.skill,
            "summary": request.summary,
            "tier": request.tier.name,
            "expires_at": time.time() + self.timeout,
            "always": standing[1] if standing else "",   # what "Always allow" would cover; "" when not offered
        }
        event = threading.Event()
        slot = {"row": row, "event": event, "approved": False, "request": request}
        with self.lock:
            self.pending[ident] = slot
        self.app.emit("approval", data={"id": ident})
        deadline = time.monotonic() + self.timeout
        try:
            try:
                from .channel_delivery import approval
                approval(self.app, row)
            except Exception:
                self.app.emit('delivery_error', 'Approval notification could not be queued; use the desktop approval.')
            while (
                time.monotonic() < deadline
                and not self.app.closed
                and not (cancel and cancel.is_set())
            ):
                if event.wait(min(0.1, max(0, deadline - time.monotonic()))):
                    return (
                        slot["approved"]
                        and not self.app.closed
                        and not (cancel and cancel.is_set())
                        and time.monotonic() < deadline
                    )
            return False
        finally:
            with self.lock:
                self.pending.pop(ident, None)
            self.app.emit("approval", data={"id": ident, "resolved": True})

    def listing(self):
        with self.lock:
            return [
                slot["row"].copy() for slot in self.pending.values() if not slot["event"].is_set()
            ]

    def decide(self, ident, approved, always=False):
        if not isinstance(approved, bool) or not isinstance(always, bool):
            raise ValueError("Choose approve or deny")
        if always and not (approved and self.rules):
            raise ValueError("Only an approved action can be always allowed")
        with self.lock:
            slot = self.pending.get(ident)
            if not slot or slot["event"].is_set() or slot["row"]["expires_at"] <= time.time():
                raise ValueError("This approval expired or was already answered")
            if always:
                self.rules.add(slot["request"])          # refuses what may only be approved once
            slot["approved"] = approved
            slot["event"].set()
        return {"ok": True}
