"""A compact current-work summary, independent of historical OEE scores."""


def current_work(app):
    with app.lock:
        tasks = app.store.tasks(active=True)
        queued = sum(t["kind"] != "helper" and t["status"] == "queued" for t in tasks)
        helpers = sum(t["kind"] == "helper" and t["status"] == "running" for t in tasks)
        if app.closed or app.runtime is None:
            helpers = 0
        task = app.store.task_by_id(app.current_request)
        title = (task["task"].splitlines() or [""])[0][:200] if task else ""
        approvals = app.approvals.listing()
        state, label, detail = "standby", "Standing by", "Ready for your next task."
        if app.closed:
            state, label, detail = "offline", "Offline", "The agent is stopped."
        elif app.status == "switching":
            state, label, detail = "starting", "Switching conversation", "Loading another conversation."
        elif app.status == "starting":
            state, label, detail = "starting", "Starting", "Preparing the agent."
        elif app.status == "error":
            state, label, detail = (
                "offline",
                "Needs attention",
                app.error or "The agent could not start.",
            )
        elif app.runtime is None or app.status == "stopped":
            state, label, detail = "offline", "Offline", "Start the agent to run work."
        elif approvals:
            state, label, detail = (
                "waiting",
                "Waiting for approval",
                title or "A tool needs your approval.",
            )
        elif getattr(app.engine, "scene_status", {}).get("waiting"):
            state, label, detail = (
                "waiting",
                "Waiting for a cue",
                "The scripted scene needs your next cue.",
            )
        elif app.status == "working" and task and task["status"] == "running":
            state, label, detail = "working", "Working", title
        elif helpers:
            state, label, detail = (
                "working",
                "Sub-agents working",
                "The primary agent is waiting for helper results.",
            )
        elif queued:
            state, label, detail = "queued", "Work queued", "The next task is waiting to start."
        elif app.status == "working":
            state, label, detail = "working", "Working", "The agent is processing work."
        elif app.microphone is not None:
            detail = "Listening. Automatic work waits while the microphone is in use."
        elif app.dictation.busy:
            detail = "Waiting for dictation to finish."
        return {
            "state": state,
            "label": label,
            "detail": detail,
            "queued": queued,
            "helpers": helpers,
        }
