"""Desktop scheduling for the existing staged Deep Think runner.

Uses the primary worker, model lifecycle, task receipts and permission policy.
No second model or unapproved background task is launched.
"""

from __future__ import annotations

import time
from ..background.deepthink_runner import run_one_task
from ..background.deepthink_verify import MUTATING_TOOLS, _FAILURE_SIGNATURES
from ..core.cancellation import turn_cancellation
from . import settings as config
from .operator_state import BusyError
from .work_cadence import idle_reason
from .deepthink_plan import Planner


class DeepThink:
    def __init__(self, app):
        self.app = app
        self.session = ""
        self.stage = "Idle"
        self.card_id = ""

    def configure(self, values):
        with self.app.lock:
            if self.session:
                raise BusyError("Wait for Deep Think to finish before changing its configuration")
            selected = config.DeepThinkSettings.model_validate(values)
            self.app.settings = self.app.settings.model_copy(update={"deepthink": selected})
            config.save(self.app.settings_path, self.app.settings)
        return self.snapshot()

    def pause(self):
        if self.app.settings.deepthink.enabled:
            self.app.settings.deepthink.enabled = False
            config.save(self.app.settings_path, self.app.settings)

    def snapshot(self):
        settings = self.app.settings.deepthink
        actions = self.app.store.tasks(kind="deepthink")
        now = time.time()
        recent = [a for a in actions if a["created"] > now - 3600]
        delay = max(0, actions[0]["created"] + settings.cooldown_s - now) if actions else 0
        if len(recent) >= settings.max_actions_per_hour:
            delay = max(delay, min(a["created"] for a in recent) + 3600 - now)
        return {
            "config": settings.model_dump(),
            "stage": self.stage,
            "card_id": self.card_id,
            "active": bool(self.session),
            "waiting_for": idle_reason(self.app),
            "next_eligible_in_s": round(delay),
            "actions_last_hour": len(recent),
        }

    def tick(self):
        with self.app.lock:
            state = self.snapshot()
            if (
                not state["config"]["enabled"]
                or state["waiting_for"]
                or state["next_eligible_in_s"]
            ):
                return
            for card in self.app.work_board.board.list(column='ready'):
                if card.source != 'deepthink':
                    continue
                if card.goal_id and self.app.store.goal(card.goal_id)['status'] in {'paused', 'completed'}:
                    continue
                return self.enqueue(card.id)

    def enqueue(self, card_id):
        from .operator_jobs import submit

        app = self.app
        with app.lock, app.work_board.board.lock:
            why = idle_reason(app)
            if why:
                raise BusyError(why)
            card = app.work_board.card(card_id)
            if card.source != "deepthink" or card.column != "ready":
                raise ValueError("Approve a pending Deep Think proposal first")
            if card.goal_id and app.store.goal(card.goal_id)['status'] in {'paused', 'completed'}:
                raise ValueError('Resume the linked goal before assigning Deep Think work')
            session = f"daemon_{card.id}_{card.attempts + 1}"
            result = submit(app, card.title, kind="deepthink", task_session=session,
                            goal_id=card.goal_id, work_id=card.id, work_source='deepthink')
            app.work_board.board.update(
                card.id, request_id=result["request_id"], session=session, review_required=False
            )
            app.work_board.proposals.mark_in_progress(card.id)
        app.emit("work")
        return result

    def run(self, rid, cancel):
        app = self.app
        card = next(c for c in app.work_board.board.list() if c.request_id == rid)
        task = app.work_board.proposals.get(card.id)
        self.session, self.card_id = card.session, card.id
        settings = app.settings.deepthink
        overrides = {
            k: v
            for k, v in {"model": settings.model, "model_path": settings.model_path}.items()
            if v
        }
        restart = bool(overrides or app.engine)
        outcome, answer, final_reply = "failed", "", ""

        def check():
            if cancel.is_set():
                raise InterruptedError("Deep Think stopped")

        def stage(name):
            self.stage = name
            app.status = "working"
            app.work_metrics.sample()
            app.emit("thinking", f"Deep Think · {name}", {"session": self.session})

        def execute(_client, prompt, **_):
            nonlocal final_reply
            check()
            result = app.runtime.run_turn(
                prompt,
                session_key=self.session,
                on_delta=lambda delta: app.emit("delta", delta, {"session": self.session}),
            )
            check()
            if result.outcome != "completed":
                raise RuntimeError(result.error or result.halt_reason or result.outcome)
            final_reply = result.text
            return final_reply

        def verify(_layout, _task_id, text):
            if _FAILURE_SIGNATURES.search(text or ""):
                return False, "the final answer admits failure"
            calls = app.store.activity(request=rid)
            successful = sorted(
                {
                    e["text"]
                    for e in calls
                    if e["event"] == "tool"
                    and e["text"] in MUTATING_TOOLS
                    and (e.get("data") or {}).get("phase") == "result"
                    and (e.get("data") or {}).get("ok") is True
                }
            )
            return (
                (True, "successful tool receipts: " + ", ".join(successful))
                if successful
                else (False, "no successful change recorded during this run")
            )

        app.store.task(rid, "operator", card.title, "running")
        try:
            stage("Preparing model")
            if restart:
                app._start_runtime(model_override=overrides, with_voice=False)
            with turn_cancellation(cancel):
                check()
                answer = run_one_task(
                    Planner(app.runtime, cancel),
                    app.work_board.proposals,
                    app.layout,
                    task,
                    execute,
                    on_stage=stage,
                    check_cancel=check,
                    verify=verify,
                )
            outcome = "completed" if answer == "done" else "failed"
            answer = (
                (final_reply + "\n\n" if final_reply else "")
                + app.work_board.card(card.id).result
                + (f"\n{answer}" if answer.startswith("retried:") else "")
            )
        except Exception as exc:
            outcome = "interrupted" if cancel.is_set() else "failed"
            answer = str(exc)
            app.work_board.board.move(card.id, "blocked")
            app.work_board.board.update(card.id, result=answer, review_required=True)
        finally:
            try:
                if restart and not app.closed:
                    stage("Restoring chat model")
                    app._start_runtime()
            except Exception as exc:
                outcome = "failed"
                answer += f"\nCould not restore chat model: {exc}"
                app._shutdown_runtime()
                app.status = "error"
                app.error = answer
            app.store.task(rid, "operator", card.title, outcome, answer)
            app.emit("assistant", answer, {"session": self.session, "outcome": outcome})
            self.session, self.card_id, self.stage = "", "", "Idle"
            app.emit("work")
