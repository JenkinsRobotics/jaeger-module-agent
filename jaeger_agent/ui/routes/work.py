"""Agent-space work controls. All writes use the host's same-origin gate."""


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or not path.startswith("/api/work/"):
        return None
    if method == "GET" and path == "/api/work/board":
        return 200, {"cards": app.work_board.snapshot(), "items": app.work_index.snapshot(),
                     "cadence": app.cadence.snapshot(), "deepthink": app.deepthink.snapshot(),
                     "dispatch": app.dispatcher.snapshot(), "reviews": app.work_metrics.reviews()}
    if path == '/api/work/metrics' and method in {'GET', 'POST'}:
        return 200, app.work_metrics.snapshot((body or {}).get('hours', 24))
    if method != "POST":
        return None
    if path == "/api/work/cards/save":
        value = app.work_board.save(body)
    elif path == "/api/work/cards/move":
        value = app.work_board.move(body.get("id"), body.get("column"))
    elif path == "/api/work/cards/run":
        value = app.work_board.run(body.get("id"), body.get("session"))
    elif path == "/api/work/cards/delete":
        value = app.work_board.remove(body.get("id"))
    elif path == "/api/work/project":
        value = app.work_board.project(body)
    elif path == "/api/work/proposals":
        value = app.work_board.proposal(body)
    elif path == "/api/work/cadence":
        with app.lock:
            value = app.cadence.store.configure({k: v for k, v in body.items() if k != "?"})
        app.emit("work")
    elif path == "/api/work/cadence/goal":
        value = app.cadence.enroll(body.get("id"), body.get("enabled"))
    elif path == "/api/work/cadence/step":
        value = app.cadence.step(manual=True)
    elif path == '/api/work/review':
        value = app.work_metrics.review(body.get('request_id'), body.get('accepted'))
    else:
        return None
    return 200, value
