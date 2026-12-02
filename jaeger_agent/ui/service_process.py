"""Own and supervise only the desktop's operator subprocess."""

import subprocess
import threading
import time


class ServiceProcess:
    def __init__(self, command, env, log, client, root, logger):
        self.command, self.env, self.log = command, env, log
        self.client, self.root, self.logger = client, root, logger
        self.child = None
        self.stopped = threading.Event()
        self.thread = None
        self.restarts = []
        self.on_restart = None
        self.restarting = False

    def start(self):
        self.child = subprocess.Popen(
            self.command, env=self.env, stdout=self.log, stderr=self.log, start_new_session=True
        )
        deadline = time.monotonic() + 20
        try:
            while not self.client.running(self.root):
                if self.child.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"Operator did not start; see {self.root / 'operator.log'}")
                time.sleep(0.15)
        except BaseException:
            self.close()
            raise
        self.thread = threading.Thread(
            target=self.watch, daemon=True, name="jaeger-service-monitor"
        )
        self.thread.start()

    def recover(self):
        """Recover the HTTP surface, leaving inference stopped after an unexpected exit."""
        if self.stopped.is_set() or self.child is None or self.child.poll() is None:
            return
        code = self.child.returncode
        if self.client.running(self.root):
            self.child = None  # A separately launched process owns the endpoint now.
            return
        now = time.monotonic()
        self.restarts = [t for t in self.restarts if t > now - 600]
        if self.stopped.is_set() or len(self.restarts) >= 3:
            return
        self.restarts.append(now)
        self.logger.error(
            "Owned operator exited with code %s; recovering settings and chat without replaying work",
            code,
        )
        command = [arg for arg in self.command if arg != "--start"]
        self.child = subprocess.Popen(
            command, env=self.env, stdout=self.log, stderr=self.log, start_new_session=True
        )

    def watch(self):
        while not self.stopped.wait(2):
            try:
                request = self.env.get("JAEGER_DESKTOP_RESTART_FILE")
                if request and self.on_restart and not self.restarting:
                    from pathlib import Path
                    from ..updates.profile import read
                    import os
                    data = read(request)
                    if data.get("desktop_pid") == os.getpid() and self.child and data.get("service_pid") == self.child.pid:
                        self.restarting = True
                        Path(request).unlink(missing_ok=True)
                        self.on_restart()
                if not self.restarting:
                    self.recover()
            except Exception:
                self.logger.exception("Could not recover operator service")

    def close(self):
        self.stopped.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=4)
        if self.child and self.child.poll() is None:
            import signal

            self.child.send_signal(signal.SIGINT)
            try:
                self.child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.child.terminate()
                try:
                    self.child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=3)
