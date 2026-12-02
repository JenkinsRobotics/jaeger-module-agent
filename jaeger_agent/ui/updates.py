"""Operator adapter for the public product update service."""

from pathlib import Path
from .. import __version__
from ..updates import Product, UpdateManager

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "https://github.com/JenkinsRobotics/jaeger-module-agent"


def product():
    return Product(
        "Jaeger Agent", "jaeger-agent", "jaeger_agent.ui.host", __version__, REPOSITORY, ROOT
    )


def git(*args):
    from ..updates.source import git as read

    return read(ROOT, *args)


def checkout():
    return (ROOT / ".git").exists()


def manager(app):
    if getattr(app, "updates", None) is None:

        def gate(on):
            with app.lock:
                if on:
                    app._idle()
                    if not app.jobs.empty() or app.microphone is not None:
                        raise ValueError(
                            "Finish queued work and turn off the microphone before updating or restarting."
                        )
                app.maintenance = on

        app.updates = UpdateManager(
            product(), app.root, gate=gate, project=getattr(app, "project", None)
        )
    return app.updates


def info(check=False):
    """Read-only compatibility entry point for tools without an Operator instance."""
    from ..updates import catalog, profile

    chosen = product()
    installation, message = profile.policy(chosen)
    result = {
        "version": chosen.version,
        "repository": REPOSITORY,
        "releases": REPOSITORY + "/releases",
        "installation": installation,
        "message": message,
        "can_install": False,
        "migration_available": True,
    }
    if check:
        try:
            result.update(catalog.latest(chosen))
        except Exception:
            result["release_error"] = "Release lookup unavailable; retry when connected."
    from ..updates import source

    result.update(source.info(chosen, check, git))
    return result


def configure_host(app, screen, args, argv):
    """Register a process restart only for a host whose command we own."""
    import os
    import signal
    import threading
    from ..updates import profile, restart

    updates = manager(app)
    from .update_lifecycle import server_command

    command = server_command(args, app.root)

    def relaunch():
        desktop_file = os.environ.get("JAEGER_DESKTOP_RESTART_FILE")
        if desktop_file:
            parent = int(os.environ.get("JAEGER_DESKTOP_PID", "0"))
            if parent < 1:
                raise ValueError("The desktop restart owner is unavailable")
            os.kill(parent, 0)
            profile.write(Path(desktop_file), {"desktop_pid": parent, "service_pid": os.getpid()})
        else:
            restart.launch(
                app.root,
                command,
                [os.getpid()],
                health_url=f"http://127.0.0.1:{args.port}/api/updates",
                state_dir=app.root,
            )
            threading.Timer(0.4, lambda: os.kill(os.getpid(), signal.SIGINT)).start()

    updates.restart = relaunch
    screen.restart = updates.request_restart
    updates.automatic()
