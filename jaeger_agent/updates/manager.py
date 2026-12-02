"""Persist update state, serialize installs, and expose truthful progress to every UI."""

import os
from pathlib import Path
import threading
import time
import sys
from . import catalog, profile, staging, source


class UpdateManager:
    def __init__(self, product, root, *, gate, restart=None, project=None, prefix=None):
        self.product, self.root = product, Path(root) / ".updates"
        self.gate, self.restart = gate, restart
        self.prefix = Path(prefix or sys.prefix).absolute()
        self.installation, self.message = profile.policy(
            product, project=project, prefix=self.prefix
        )
        self.profile = profile.extras(product, self.prefix)
        self.file = self.root / "status.json"
        self.pending_file = self.root / "pending.json"
        self.state = profile.read(self.file)
        self.state.setdefault("automatic", True)
        self.lock = threading.RLock()
        self.checking = False
        self.installing = False
        self.timer = None
        if self.state.get("phase") in {"installing", "checking"}:
            self.state.update(
                phase="failed",
                error="The previous update was interrupted. The current environment was not changed.",
            )
        self.env_lock = self.prefix.parent / ("." + self.prefix.name + ".jaeger-update.lock")

    def save(self, **values):
        with self.lock:
            self.state.update(values)
            profile.write(self.file, self.state)

    def info(self):
        with self.lock:
            # The restart helper finishes after this process starts; observe its receipt.
            self.state.update(profile.read(self.file))
            state = dict(self.state)
        latest = state.get("latest_release")
        pending = profile.read(self.pending_file)
        return {
            **state,
            **self.profile,
            "version": self.product.version,
            "product_name": self.product.name,
            "repository": self.product.repository,
            "releases": self.product.repository + "/releases",
            "installation": self.installation,
            "can_install": self.installation == "package",
            "can_restart": self.restart is not None,
            "message": self.message,
            "checking": self.checking,
            "installing": self.installing,
            "update_available": bool(
                latest
                and catalog.number(latest) > (catalog.number(self.product.version) or (0, 0, 0))
            ),
            "state_dir": str(self.root.parent.resolve()),
            "pending_version": pending.get("tag"),
            "migration_available": True,
        }

    def check(self):
        with self.lock:
            if self.checking:
                return self.info()
            self.checking = True
            self.save(last_checked=time.time(), release_error="")
        try:
            found = catalog.latest(self.product)
            self.save(**found, **source.info(self.product, check=True), release_error="")
        except (OSError, ValueError, TimeoutError) as exc:
            self.save(release_error=str(exc)[:500])
        except Exception:
            self.save(release_error="Release lookup unavailable; retry when connected.")
        finally:
            self.checking = False
        return self.info()

    def automatic(self):
        now = time.time()
        with self.lock:
            if self.timer is None and self.state["automatic"]:

                def tick():
                    self.timer = None
                    self.automatic()

                self.timer = threading.Timer(3600, tick)
                self.timer.daemon = True
                self.timer.start()
            checked = self.state.get("last_checked", 0)
            if not self.state["automatic"] or self.checking or (checked and now - checked < 86400):
                return
            # Reserve the daily attempt before starting the thread, even on network failure.
            self.save(last_checked=now)
        threading.Thread(target=self.check, daemon=True, name="release-check").start()

    def preferences(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Automatic checking must be true or false")
        self.save(automatic=enabled)
        if enabled:
            self.automatic()
        elif self.timer:
            self.timer.cancel()
            self.timer = None
        return self.info()

    def acquire_environment(self):
        try:
            fd = os.open(self.env_lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            owner = profile.read(self.env_lock)
            try:
                pid = int(owner.get("pid", 0))
                if pid < 1:
                    raise ValueError("Invalid update owner")
                os.kill(pid, 0)
            except (ProcessLookupError, ValueError):
                if profile.read(Path(owner.get("state", "")) / "pending.json"):
                    raise ValueError(
                        "An update is prepared for this environment. Reopen its original application and restart to finish it."
                    ) from None
                self.env_lock.unlink(missing_ok=True)
                return self.acquire_environment()
            raise ValueError(
                "Another update owns this environment. Finish or restart that application first."
            ) from None
        with os.fdopen(fd, "w") as file:
            import json

            json.dump({"pid": os.getpid(), "state": str(self.root)}, file)

    def install(self, tag, selected=None, *, reinstall=False, background=True):
        with self.lock:
            if self.installation != "package":
                raise ValueError(self.message)
            if self.root.parent.resolve().is_relative_to(self.prefix.resolve()):
                raise ValueError(
                    "The state folder must be outside the application environment before using in-app updates."
                )
            if self.installing or profile.read(self.pending_file):
                raise ValueError(
                    "An update is already prepared or in progress. Restart to finish it."
                )
            if self.restart is None:
                raise ValueError(
                    "This host cannot restart itself. Launch the standalone desktop or server to update."
                )
            if selected is None:
                if self.profile["extras_source"] == "review":
                    raise ValueError("Review and confirm the installation extras before updating.")
                selected = self.profile["extras"]
            if not isinstance(selected, list) or any(not isinstance(x, str) for x in selected):
                raise ValueError("Extras must be a list of installed capability names")
            if set(selected) - set(self.profile["available_extras"]):
                raise ValueError("Unknown installation extra")
            # gate(True) checks all work under the application's submission lock.
            self.gate(True)
            try:
                self.acquire_environment()
            except Exception:
                self.gate(False)
                raise
            self.installing = True
            self.save(
                phase="installing", error="", progress="Checking the newest published release…"
            )

        def work():
            try:
                found = catalog.latest(
                    self.product
                )  # ignore all page-supplied refs except the freshly found stable tag
                if tag != found["latest_release"]:
                    raise ValueError("The newest release changed. Check for updates again.")
                current = catalog.number(self.product.version)
                if catalog.number(tag) < current or (
                    catalog.number(tag) == current and not reinstall
                ):
                    raise ValueError(
                        "No newer release is available. Use Reinstall this release explicitly."
                    )
                prepared = staging.stage(
                    self.product,
                    tag,
                    found["release_commit"],
                    sorted(set(selected)),
                    lambda message: self.save(progress=message),
                    prefix=self.prefix,
                )
                profile.write(self.pending_file, prepared)
                self.save(
                    **found,
                    phase="ready",
                    progress="Update prepared. Restart now to use it.",
                    error="",
                )
            except Exception as exc:
                self.save(
                    phase="failed",
                    error=str(exc)[:1800],
                    progress="Update failed. The current application is unchanged.",
                )
                self.env_lock.unlink(missing_ok=True)
            finally:
                self.installing = False
                self.gate(False)

        if background:
            threading.Thread(target=work, daemon=True, name="release-install").start()
        else:
            work()
        return self.info()

    def request_restart(self):
        with self.lock:
            if self.installing:
                raise ValueError("Wait for the update to finish preparing")
            if self.restart is None:
                raise ValueError("This host owns its lifecycle; restart it through its launcher")
            self.gate(True)
            try:
                self.restart()
            except Exception:
                self.gate(False)
                raise
        return {"ok": True, "restarting": True}
