"""Temporary read-only helpers supervised by one primary JaegerAgent.

The orchestration pattern comes from JaegerAI. Workers use JaegerAgent's
existing loop, cannot delegate, and share a serialized model adapter. They
receive an explicit subset of the parent's tools and no physical actuators.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field, replace
import threading
import time
import uuid

from pydantic import BaseModel, Field
from jaeger_os.core.tools.tool_schema import ToolDef
from ..loop.jaeger_agent import JaegerAgent
from ..loop.budget import TurnLimits
from ..loop.interrupt import AgentInterrupted, interruptible_call
from ..util.context_guard import ContextBudget, ContextGuard
from .cancellation import turn_cancellation


class SerializedAdapter:
    """Share one loaded model; never run concurrent inference on its KV cache."""
    def __init__(self, adapter):
        self.adapter = adapter
        self.lock = threading.Lock()

    def __getattr__(self, name):
        return getattr(self.adapter, name)

    def call(self, formatted, interrupt_event, **kwargs):
        while not self.lock.acquire(timeout=.05):
            if interrupt_event.is_set():
                raise AgentInterrupted()
        try:
            if interrupt_event.is_set():
                raise AgentInterrupted()
            return self.adapter.call(formatted, interrupt_event, **kwargs)
        finally:
            self.lock.release()


@dataclass
class Helper:
    id: str
    parent: str
    task: str
    cancel: threading.Event = field(default_factory=threading.Event)
    future: object = None


class BoundedHelpers:
    def __init__(self, store, *, max_workers=2, timeout_s=120, emit=None):
        self.store, self.timeout_s, self.emit = store, timeout_s, emit or (lambda *_: None)
        self.max_workers = max_workers
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="jaeger-helper")
        self.lock = threading.RLock()
        self.active: dict[str, Helper] = {}
        self.closed = False

    def spawn(self, parent_id: str, parent: JaegerAgent, task: str, *, wait: bool = True):
        task = task.strip()
        if not task or len(task) > 12000:
            raise ValueError("Helper task must contain 1–12000 characters")
        with self.lock:
            if self.closed or parent.interrupted:
                raise RuntimeError("Parent is stopped")
            if len(self.active) >= self.max_workers:
                raise RuntimeError("Helper capacity is full; wait for a result first")
            item = Helper(uuid.uuid4().hex, parent_id, task)
            self.active[item.id] = item
            self.store.task(item.id, parent_id, task, "queued")
            # An explicit allowlist prevents global-registry refresh from
            # expanding authority. Unclassified and hardware tools stay out.
            tools = [t for t in parent.all_tools if t.side_effect == "read" and
                     t.name not in {"delegate_task", "delegate_status", "get_credential", "list_credentials"}]
            def bounded(tool):
                def call(**args):
                    ctx = copy_context()
                    return interruptible_call(lambda: ctx.run(tool.fn, **args), item.cancel,
                                              stale_timeout=self.timeout_s)
                return replace(tool, fn=call)
            tools = [bounded(t) for t in tools]
            budget = parent.context_guard.budget if parent.context_guard else ContextBudget()
            child = JaegerAgent(adapter=parent.primary_adapter, tools=tools,
                system_prompt="You are a temporary read-only helper for a robot's primary agent. "
                              "Return evidence and unresolved questions. You cannot move the robot or delegate.",
                max_iterations=min(parent.max_iterations, 12),
                turn_limits=TurnLimits(tool_calls=12, elapsed_s=self.timeout_s),
                context_guard=ContextGuard(ContextBudget(ctx_window=budget.ctx_window,
                    reserve_for_completion=budget.reserve_for_completion, artifact_dir=budget.artifact_dir)))
            from ..loop.callbacks import AgentCallbacks
            from .tool_activity import ToolActivity
            child.callbacks = AgentCallbacks(tool_event=ToolActivity(lambda name, record:
                self.emit("tool", {**record, "name": name, "helper_id": item.id, "session": parent_id})))
            context = copy_context()
            item.future = self.pool.submit(context.run, self._run, item, child)
        if not wait:
            return {"id": item.id, "status": "queued"}
        # The deadline cancels the worker, rather than just abandoning wait().
        while not item.future.done():
            if parent.interrupted:
                item.cancel.set()
            time.sleep(.02)
        return item.future.result()

    def _run(self, item, child):
        timer = threading.Timer(self.timeout_s, item.cancel.set)
        timer.daemon = True
        timer.start()
        try:
            self.store.task(item.id, item.parent, item.task, "running")
            self.emit("helper", {"id": item.id, "status": "running", "task": item.task, "session": item.parent})
            from jaeger_os.core.safety.permissions import PermissionPolicy, PolicyMode, use_policy
            with turn_cancellation(item.cancel), use_policy(PermissionPolicy(mode=PolicyMode.READ_ONLY)):
                answer = child.run_turn(item.task)
            status = "interrupted" if item.cancel.is_set() else "incomplete" if child.last_halt_reason else "completed"
        except Exception as exc:
            status, answer = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            timer.cancel()
        self.store.task(item.id, item.parent, item.task, status, answer)
        self.emit("helper", {"id": item.id, "status": status, "task": item.task, "session": item.parent})
        with self.lock:
            self.active.pop(item.id, None)
        return {"id": item.id, "status": status, "result": answer}

    def cancel(self, parent: str | None = None, task_id: str | None = None):
        with self.lock:
            for item in self.active.values():
                if (parent is None or item.parent == parent) and (task_id is None or item.id == task_id):
                    item.cancel.set()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel()
        self.pool.shutdown(wait=True)

    def tools(self, parent_id, parent):
        class DelegateArgs(BaseModel):
            task: str = Field(min_length=1, max_length=12000)
            wait: bool = True

        class StatusArgs(BaseModel):
            pass

        return [
            ToolDef("delegate_task", "Assign a bounded read-only task to a temporary helper. "
                    "The primary agent keeps control of the robot. wait=false returns a task id.", DelegateArgs,
                    lambda task, wait=True: self.spawn(parent_id, parent, task, wait=wait), side_effect="external"),
            ToolDef("delegate_status", "Read this session's helper results.", StatusArgs,
                    lambda: {"tasks": self.store.tasks(parent_id)}, side_effect="read"),
        ]
