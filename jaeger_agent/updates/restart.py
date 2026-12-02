"""Standalone restart helper. Only a host-created plan can replace an environment."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tempfile
import uuid
import signal


def write(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, indent=2)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def launch(root, command, pids, *, health_url, state_dir):
    """Copy the helper outside the environment before the host closes itself."""
    root = Path(root) / ".updates"
    root.mkdir(parents=True, exist_ok=True)
    helper = root / "restart-helper.py"
    shutil.copy2(__file__, helper)
    plan = root / "restart-plan.json"
    write(
        plan,
        {
            "command": command,
            "pids": pids,
            "cwd": os.getcwd(),
            "health_url": health_url,
            "state_dir": str(state_dir),
        },
    )
    with (root / "restart.log").open("a") as log:
        subprocess.Popen(
            [sys._base_executable, "-I", str(helper), str(plan)],
            stdout=log,
            stderr=log,
            start_new_session=True,
        )


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def activate(plan_file):
    root = plan_file.parent
    plan = json.loads(plan_file.read_text())
    status_file = root / "status.json"
    status = json.loads(status_file.read_text()) if status_file.exists() else {}
    pending_file = root / "pending.json"
    pending = json.loads(pending_file.read_text()) if pending_file.exists() else {}
    environment = Path(pending["environment"]) if pending else None
    backup = (
        environment.with_name("." + environment.name + "-previous-" + uuid.uuid4().hex[:8])
        if environment
        else None
    )
    staged = Path(pending["staged"]) if pending else None
    child = None
    swapped = False
    try:
        deadline = time.monotonic() + 45
        while any(alive(pid) for pid in plan["pids"]):
            if time.monotonic() > deadline:
                raise RuntimeError("The old application did not close; no files were changed.")
            time.sleep(0.15)
        if pending:
            os.replace(environment, backup)
            try:
                os.replace(staged, environment)
                swapped = True
            except BaseException:
                os.replace(backup, environment)
                raise
        env = os.environ.copy()
        for name in (
            "PYTHONHOME",
            "PYTHONPATH",
            "__PYVENV_LAUNCHER__",
            "JAEGER_DESKTOP_RESTART_FILE",
            "JAEGER_DESKTOP_PID",
        ):
            env.pop(name, None)
        with (root / "restart.log").open("a") as log:
            child = subprocess.Popen(
                plan["command"],
                cwd=plan["cwd"],
                env=env,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        from urllib.request import urlopen

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                with urlopen(plan["health_url"], timeout=2) as response:
                    state = json.load(response)
                if (
                    state.get("version") == pending.get("tag", "").lstrip("v") or not pending
                ) and state.get("state_dir") == plan["state_dir"]:
                    status = json.loads(status_file.read_text()) if status_file.exists() else {}
                    status.update(
                        phase="complete",
                        progress="Restart complete. The application is running.",
                        error="",
                        previous_environment=str(backup) if backup else None,
                    )
                    write(status_file, status)
                    pending_file.unlink(missing_ok=True)
                    return
            except (OSError, ValueError):
                pass
            if child.poll() is not None:
                raise RuntimeError("The updated application exited during startup.")
            time.sleep(0.3)
        raise RuntimeError("The updated application did not pass its startup check.")
    except BaseException as exc:
        if child and child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM) if os.name != "nt" else child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL) if os.name != "nt" else child.kill()
                child.wait(timeout=5)
        if swapped:
            failed = environment.with_name(
                "." + environment.name + "-failed-update-" + uuid.uuid4().hex[:8]
            )
            os.replace(environment, failed)
            os.replace(backup, environment)
            pending_file.unlink(missing_ok=True)
            subprocess.Popen(plan["command"], cwd=plan["cwd"], env=env, start_new_session=True)
        status = json.loads(status_file.read_text()) if status_file.exists() else {}
        status.update(
            phase="failed",
            error=str(exc),
            progress="Restart failed. The previous environment was retained.",
        )
        write(status_file, status)
    finally:
        if environment:
            (environment.parent / ("." + environment.name + ".jaeger-update.lock")).unlink(
                missing_ok=True
            )
        plan_file.unlink(missing_ok=True)


if __name__ == "__main__":
    activate(Path(sys.argv[1]))
