"""Fair idle pickup on the primary queue, respecting each source's opt-in policy."""

import time

from .work_cadence import idle_reason


class WorkDispatcher:
    def __init__(self, app):
        self.app = app
        self.cursor = 0
        self.error = ""

    def ready_cards(self):
        app = self.app
        config = app.cadence.store.config()
        if not config["dispatch_ready"]:
            return None
        recent = [
            t
            for t in app.store.tasks(since=time.time() - 3600, limit=-1)
            if t.get("work_source") == "board-auto" and t["created"] >= time.time() - 3600
        ]
        if len(recent) >= config["max_actions_per_hour"]:
            return None
        cards = [
            c
            for c in app.work_board.board.list()
            if c.auto_run and c.column == "ready" and c.source != "deepthink"
        ]
        cards.sort(key=lambda c: ({"high": 0, "med": 1, "low": 2}[c.priority], c.created_at))
        for card in cards:
            if card.goal_id and app.store.goal(card.goal_id)["status"] in {"paused", "completed"}:
                continue
            if app.work_board.children_active(card):
                continue
            return app.work_board.run(card.id, automatic=True)
        return None

    def tick(self):
        from .schedules import tick
        from .helper_work import dispatch as helper_results

        app = self.app
        with app.lock:
            if idle_reason(app):
                return None
            lanes = [lambda: tick(app), app.cadence.step, app.deepthink.tick, self.ready_cards, app.channels.dispatch, lambda: helper_results(app)]
            self.error = ""
            for offset in range(len(lanes)):
                if idle_reason(app):
                    return None
                index = (self.cursor + offset) % len(lanes)
                try:
                    result = lanes[index]()
                except Exception as exc:
                    self.error = str(exc)
                    app.emit("schedule_error", str(exc))
                    continue
                if result:
                    self.cursor = (index + 1) % len(lanes)
                    return result
            return None

    def snapshot(self):
        app = self.app
        config = app.cadence.store.config()
        return {
            "waiting_for": idle_reason(app),
            "error": self.error,
            "ready_cards_enabled": config["dispatch_ready"],
            "schedules_enabled": app.settings.automation.enabled,
            "goals_enabled": config["enabled"],
            "deepthink_enabled": app.settings.deepthink.enabled,
            "policy": "Round-robin idle pickup; owner messages use the primary queue first. Limits and approvals still apply.",
        }
