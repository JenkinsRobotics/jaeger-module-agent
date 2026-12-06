"""Scoped settings edits and operator-owned data controls."""
import os
from contextlib import nullcontext
from pathlib import Path
from . import settings as config


def patch(app, values):
    changes = values.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Provide settings changes")
    screen = getattr(app, "robot_screen", None)
    with (screen.lock if screen else nullcontext()), app.lock:
        current = app.settings.model_dump()
        expected = values.get("expected", {})
        for section, fields in changes.items():
            if section not in current or not isinstance(current[section], dict) or not isinstance(fields, dict):
                raise ValueError("Choose a settings section")
            for key, value in fields.items():
                if key not in current[section]:
                    raise ValueError(f"Unknown setting: {section}.{key}")
                if key in expected.get(section, {}) and current[section][key] != expected[section][key]:
                    from .service import BusyError
                    raise BusyError("These settings changed in another window. Reload before saving.")
            current[section].update(fields)
        candidate = config.Settings.model_validate(current)
        hot = set(changes) <= {"app", "automation"}
        # The voice alone, while the voice engine runs: only the voice part opens again (operator_jobs.set_voice),
        # on the thread that owns it. Nothing else is restarted and no other change is refused meanwhile.
        if changes == {"voice": {"voice": candidate.voice.voice}} and app.engine is not None:
            previous = app.settings.voice.voice
            import queue
            import threading
            try:
                app.jobs.put_nowait(("voice", "", previous, threading.Event()))
            except queue.Full:
                from .service import BusyError
                raise BusyError("The task queue is full") from None
            config.save(app.settings_path, candidate)
            app.settings = candidate
            app.emit("settings")
            return {"settings": app.settings.model_dump(), "restarted": False, "voice": "switching"}
        if hot:
            if candidate.app.launch_at_login != app.settings.app.launch_at_login:
                from .login_item import configure
                configure(candidate.app.launch_at_login)
            config.save(app.settings_path, candidate)
            app.settings = candidate
        else:
            app.apply(candidate.model_dump())
        app.emit("settings")
        return {"settings": app.settings.model_dump(), "restarted": not hot}


def storage(app):
    folders = {"Workspace files": app.layout.workspace_dir, "Memory and history": app.layout.memory_dir,
               "Personal skills": app.layout.skills_dir, "Scene assets": app.root / "assets",
               "Scenes": app.root / "scenes", "Backups": app.root / "backups"}
    rows = []
    for label, folder in folders.items():
        total = count = 0
        for root, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
            for name in files:
                path = Path(root) / name
                if path.is_symlink():
                    continue
                try:
                    total += path.stat().st_size
                    count += 1
                except OSError:
                    pass
        rows.append({"name": label, "path": str(folder), "bytes": total, "files": count})
    return {"root": str(app.root), "folders": rows}


def credentials(app):
    return [{"name": p.name, "configured": True} for p in sorted(app.layout.credentials_dir.glob("*"))
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".")]


def delete_credential(app, name):
    from ..core.credentials import _validate_name
    name = _validate_name(name)
    with app.lock:
        app._idle()
        path = app.layout.credentials_dir / name
        if path.is_symlink():
            raise ValueError("Cannot remove a linked credential")
        if not path.is_file():
            raise ValueError("No stored credential with that name")
        path.unlink()
        os.environ.pop(name, None)
    return {"ok": True}


def export_data(app):
    from ..memory import memory
    return {"format": "jaeger-agent-export/v1", "settings": app.settings.model_dump(),
            "conversations": app.store.export_conversations(),
            "goals": app.store.goals(limit=-1), "facts": memory.list_facts(subject=None)}

