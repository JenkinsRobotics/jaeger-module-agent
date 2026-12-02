"""Operator controls for the existing board, linked to primary task receipts."""

from __future__ import annotations

import math

from ..background.board import COLUMNS, PRIORITIES, board_for_layout
from ..background.deep_think import queue_for_layout
from .operator_state import BusyError

ACTIVE = {"queued", "running"}


def _text(value, name, maximum, required=False):
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise ValueError(f"{name} must be {'1–' if required else 'at most '}{maximum} characters")
    return value.strip()


class WorkBoard:
    def __init__(self, app):
        self.app = app
        self.board = board_for_layout(app.layout)
        self.proposals = queue_for_layout(app.layout)

    def card(self, card_id):
        card = self.board.get(card_id)
        if card is None:
            raise ValueError("Card not found")
        return card

    def reconcile(self):
        # A successful turn is evidence to review, not proof that a goal or
        # deliverable is finished. A crash/interruption is never auto-replayed.
        with self.app.lock, self.board.lock:
            for card in self.board.list():
                if card.column != "in_progress" or not card.request_id:
                    continue
                task = self.app.store.task_by_id(card.request_id)
                if (task and task["status"] in ACTIVE) or self.children_active(card):
                    continue
                self.board.update(
                    card.id,
                    result=(task or {}).get("result", "Task receipt unavailable"),
                    review_required=True,
                )
                self.board.move(card.id, "blocked")

    def snapshot(self):
        self.reconcile()
        return [c.to_dict() for c in self.board.list()]

    def save(self, values):
        with self.app.lock, self.board.lock:
            old = self.card(values["id"]) if values.get("id") else None
            if old:
                self.editable(old)
                if "updated_at" in values and values["updated_at"] != old.updated_at:
                    raise BusyError(
                        "This card changed while you were editing. Reopen it before saving."
                    )
                if old.source == "deepthink":
                    raise ValueError("Use the proposal controls for Deep Think work")
            fields = {}
            for key, maximum, required in (
                ("title", 200, True),
                ("description", 8000, False),
                ("notes", 8000, False),
            ):
                if key in values or key == "title":
                    fields[key] = _text(
                        values.get(key, getattr(old, key, "")), key.title(), maximum, required
                    )
            priority = values.get("priority", old.priority if old else "med")
            if priority not in PRIORITIES:
                raise ValueError("Choose low, med or high priority")
            goal_id = values.get("goal_id", old.goal_id if old else "")
            if goal_id:
                self.app.store.goal(goal_id)
            due = values.get("due_at", old.due_at if old else None)
            if due is not None and (
                type(due) not in {int, float}
                or not math.isfinite(due)
                or not 0 <= due <= 253402300799
            ):
                raise ValueError("Choose a valid due date")
            fields.update(priority=priority, goal_id=goal_id, due_at=due)
            if 'auto_run' in values:
                if type(values['auto_run']) is not bool:
                    raise ValueError('Automatic work must be true or false')
                fields['auto_run'] = values['auto_run']
            if "tags" in values:
                tags = values["tags"]
                if not isinstance(tags, list) or len(tags) > 20:
                    raise ValueError("Use at most 20 tags")
                fields["tags"] = list(dict.fromkeys(_text(t, "Tag", 40, True) for t in tags))
            if old is None:
                old = self.board.add(fields["title"])
            self.board.update(old.id, **fields)
            self.app.emit("work")
            return self.card(old.id).to_dict()

    def editable(self, card):
        task = self.app.store.task_by_id(card.request_id) if card.request_id else None
        if (task and task["status"] in ACTIVE) or self.children_active(card):
            raise BusyError("Stop or finish this card's task before changing it")

    def children_active(self, card):
        return bool(card.request_id) and any(
            t["parent_task"] == card.request_id for t in self.app.store.tasks(active=True)
        )

    def move(self, card_id, column):
        if column not in COLUMNS:
            raise ValueError("Unknown board column")
        with self.app.lock, self.board.lock:
            card = self.card(card_id)
            self.editable(card)
            if card.source == "deepthink":
                raise ValueError("Use the proposal controls for Deep Think work")
            self.board.move(card_id, column)
            self.board.update(card_id, review_required=False)
            if card.request_id and column in {'done', 'ready'} and self.app.store.task_by_id(card.request_id):
                self.app.work_metrics.review(card.request_id, column == 'done')
        self.app.emit("work")
        return {"ok": True}

    def run(self, card_id, session=None, *, automatic=False):
        with self.app.lock, self.board.lock:
            card = self.card(card_id)
            self.editable(card)
            if card.column == "done":
                raise ValueError("Reopen this card before assigning it")
            if card.source == "deepthink" and card.column != "ready":
                raise ValueError("Approve this proposal before assigning it")
            if card.goal_id and self.app.store.goal(card.goal_id)["status"] in {
                "paused",
                "completed",
            }:
                raise ValueError("Resume the linked goal before assigning work")
            if card.source == "deepthink":
                return self.app.deepthink.enqueue(card.id)
            text = (
                f"Work on this board card: {card.title}\n{card.description}\n{card.notes}\n"
                "Save deliverables under workspace/ using available file tools. "
                "Report actual results, output paths, sources, and blockers. Do not mark the card complete; the user reviews it."
            )
            if len(text) > 16000:
                raise ValueError("Shorten this card's instructions or notes before assigning it")
            result = self.app.submit(text, session=session, goal_id=card.goal_id,
                                     work_id=card.id, work_source='board-auto' if automatic else 'board')
            self.board.update(
                card_id,
                request_id=result["request_id"],
                session=self.app.session,
                attempts=card.attempts + 1,
                review_required=False,
            )
            self.board.move(card_id, "in_progress")
        self.app.emit("work")
        return result

    def remove(self, card_id):
        with self.app.lock, self.board.lock:
            card = self.card(card_id)
            self.editable(card)
            self.board.remove(card_id)
        self.app.emit("work")
        return {"ok": True}

    def project(self, values):
        title = _text(values.get("title"), "Project name", 200, True)
        sources = _text(values.get("sources", ""), "Sources", 4000)
        objective = _text(values.get("objective"), "Project instructions", 3000, True)
        # Save before running: project intake remains available when the model is stopped.
        with self.app.lock, self.board.lock:
            card = self.board.add(
                title,
                column="ready",
                source="project",
                description=f"Objective: {objective}\n\nSources to consult:\n{sources or 'Use the workspace and ask for missing sources.'}",
            )
        self.app.emit("work")
        return card.to_dict()

    def proposal(self, values):
        with self.app.lock, self.board.lock:
            action = values.get("action")
            if action == "add":
                task = self.proposals.add(
                    _text(values.get("title"), "Proposal", 200, True), approved=False
                )
                return self.card(task.id).to_dict()
            card = self.card(values.get("id"))
            if card.source != "deepthink":
                raise ValueError("Not a Deep Think proposal")
            self.editable(card)
            if action == "approve":
                if card.column not in {"backlog", "blocked"}:
                    raise ValueError("Only pending proposals can be approved")
                self.board.move(card.id, "ready")
                self.board.update(card.id, review_required=False)
            elif action in {"reject", "complete"}:
                if action == "complete" and not card.review_required:
                    raise ValueError("Review a task result before marking it complete")
                self.board.move(card.id, "done")
                self.board.update(
                    card.id,
                    review_required=False,
                    tags=list(
                        dict.fromkeys([*card.tags, *(["rejected"] if action == "reject" else [])])
                    ),
                )
                if card.request_id and self.app.store.task_by_id(card.request_id):
                    self.app.work_metrics.review(card.request_id, action == 'complete')
            else:
                raise ValueError("Unknown proposal action")
        self.app.emit("work")
        return {"ok": True}
