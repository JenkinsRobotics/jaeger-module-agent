"""Deep Think preferences, cancellation, and read-only plan checkpoints."""

from pathlib import Path


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or not path.startswith("/api/work/deepthink"):
        return None
    if method == "GET" and path == "/api/work/deepthink/plan":
        card = app.work_board.card(body.get("?", {}).get("id"))
        folder = Path(app.layout.memory_dir) / "deepthink_plans"
        plan = (folder / f"{card.id}.md").resolve()
        if plan.parent != folder.resolve() or card.source != "deepthink":
            raise ValueError("Not a Deep Think plan")
        return 200, {
            "text": plan.read_text() if plan.is_file() else "No plan checkpoint was produced."
        }
    if path == "/api/work/deepthink":
        if method == "GET":
            return 200, app.deepthink.snapshot()
        if method == "POST":
            return 200, app.deepthink.configure({k: v for k, v in body.items() if k != "?"})
    if method == "POST" and path == "/api/work/deepthink/stop":
        return 200, app.stop()
    return None
