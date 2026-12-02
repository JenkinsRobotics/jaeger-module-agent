from types import SimpleNamespace
from unittest.mock import Mock
from jaeger_agent.ui.service_process import ServiceProcess


def test_only_exited_owned_services_recover_without_replaying_work(tmp_path, monkeypatch):
    spawn = Mock(return_value=Mock(poll=Mock(return_value=None)))
    monkeypatch.setattr("jaeger_agent.ui.service_process.subprocess.Popen", spawn)
    service = ServiceProcess(
        ["python", "-m", "jaeger_agent.ui", "--start"],
        {},
        None,
        SimpleNamespace(running=lambda root: False),
        tmp_path,
        Mock(),
    )
    service.child = SimpleNamespace(poll=lambda: -9, returncode=-9)
    service.recover()
    assert spawn.call_args.args[0] == ["python", "-m", "jaeger_agent.ui"]
    service.recover()
    assert spawn.call_count == 1
    service.child = SimpleNamespace(poll=lambda: 1, returncode=1)
    service.client.running = lambda root: True
    service.recover()
    assert spawn.call_count == 1 and service.child is None


def test_recovery_has_a_crash_loop_limit_and_stops_during_quit(tmp_path, monkeypatch):
    exited = SimpleNamespace(poll=lambda: 1, returncode=1)
    spawn = Mock(return_value=exited)
    monkeypatch.setattr("jaeger_agent.ui.service_process.subprocess.Popen", spawn)
    service = ServiceProcess(
        ["python"], {}, None, SimpleNamespace(running=lambda root: False), tmp_path, Mock()
    )
    service.child = exited
    for _ in range(8):
        service.recover()
    assert spawn.call_count == 3
    service.restarts = []
    service.stopped.set()
    service.recover()
    assert spawn.call_count == 3


def test_real_child_exit_recovers_http_without_restarting_inference(tmp_path):
    import json
    import os
    import socket
    import sys
    import time
    import urllib.request

    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    source = """
from http.server import HTTPServer, BaseHTTPRequestHandler
import json, os, sys
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({'pid':os.getpid(), 'auto':'--start' in sys.argv}).encode())
    def log_message(self, *args): pass
HTTPServer(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()
"""

    def state():
        with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=0.2) as response:
            return json.load(response)

    def running(root):
        try:
            return bool(state())
        except OSError:
            return False

    with (tmp_path / "child.log").open("w") as log:
        service = ServiceProcess(
            [sys.executable, "-c", source, str(port), "--start"],
            os.environ.copy(),
            log,
            SimpleNamespace(running=running),
            tmp_path,
            Mock(),
        )
        try:
            service.start()
            previous = state()
            assert previous["auto"]
            service.child.kill()
            service.child.wait(timeout=3)
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if running(tmp_path):
                    break
                time.sleep(0.1)
            restored = state()
            assert restored["pid"] != previous["pid"]
            assert restored["auto"] is False
        finally:
            service.close()
        assert not running(tmp_path)
