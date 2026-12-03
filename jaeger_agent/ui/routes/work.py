"""Agent-space work controls. All writes use the host's same-origin gate."""


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or not path.startswith("/api/work/"):
        return None
    if method == "GET" and path == "/api/work/board":
        return 200, {"cards": app.work_board.snapshot(), "items": app.work_index.snapshot(),
                     "cadence": app.cadence.snapshot(), "deepthink": app.deepthink.snapshot(),
                     "dispatch": app.dispatcher.snapshot(), "reviews": app.work_metrics.reviews()}
    if method == "GET" and path == "/api/work/current":   # small enough for the menu bar to ask every few seconds
        from ..work_status import current_work
        return 200, current_work(app)
    if path == '/api/work/metrics' and method in {'GET', 'POST'}:
        return 200, app.work_metrics.snapshot((body or {}).get('hours', 24))
    if method != "POST":
        return None
    if path == '/api/work/delivery/retry':
        if body.get('acknowledge_duplicate_risk') is not True:
            raise ValueError('Check the remote conversation before retrying an uncertain delivery')
        app.channels.store.outbox.retry(body.get('id'))
        value = {'ok': True}
    elif path in {'/api/work/helper/review', '/api/work/helper/publish'}:
        from ..helper_work import artifact
        with app.lock:
            value = artifact(app, body.get('id'), publish=path.endswith('/publish'), review_token=body.get('review_token', ''))
    elif path == '/api/work/recovery':
        from ..work_recovery import inspect
        value = inspect(app, body.get('id'))
        value['message_count'] = len(value.pop('messages'))
    elif path == '/api/work/recovery/continue':
        from ..work_recovery import resume
        value = resume(app, body.get('id'), body.get('review', ''))
    elif path == "/api/work/cards/save":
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
