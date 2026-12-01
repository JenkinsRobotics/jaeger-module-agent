"""JaegerAgent operator application. Loopback HTTP around one primary runtime.

Run python -m jaeger_agent.ui. Configuration opens even when no model is
installed; model loading never blocks the settings or device pages.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote
import webbrowser

from .service import Operator, BusyError
from ..memory import memory

STATIC = Path(__file__).parent / "static"
MAX_BODY = 256_000


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    @property
    def app(self):
        return self.server.operator

    def reply(self, code, value, kind="application/json"):
        body = value if isinstance(value, bytes) else json.dumps(value, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self, mutation=False):
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            self.reply(403, {"error": "Invalid local host"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in {f"http://{h}" for h in hosts}:
            self.reply(403, {"error": "Cross-origin requests are not allowed"})
            return False
        if mutation and (self.headers.get("X-Jaeger-Request") != "1" or
                         self.headers.get("Content-Type", "").split(";")[0] != "application/json"):
            self.reply(403, {"error": "Expected a Jaeger JSON request"})
            return False
        return True

    def do_GET(self):
        if not self.trusted():
            return
        path = urlsplit(self.path).path
        try:
            if path in {"/health", "/api/state"}:
                return self.reply(200, self.app.snapshot())
            if path == "/api/settings":
                return self.reply(200, self.app.settings.model_dump())
            if path == "/api/avatar":
                return self.reply(200, self.app.avatar.snapshot())
            if path == "/api/activity":
                return self.reply(200, self.app.store.activity())
            if path == "/api/history":
                return self.reply(200, self.app.store.history(self.app.session))
            if path == "/api/tasks":
                return self.reply(200, self.app.store.tasks())
            if path == "/api/tools":
                return self.reply(200, self.app.tools())
            if path == "/api/skills":
                return self.reply(200, self.app.skills())
            if path == "/api/memory":
                return self.reply(200, memory.list_facts())
            if path == "/api/device":
                return self.reply(200, self.app.device())
            if path == "/api/models":
                return self.reply(200, self.app.models())
            if path == "/api/integrations":
                return self.reply(200, [{**c.model_dump(), **self.app.integrations.health.get(c.name, {})}
                                        for c in self.app.settings.integrations])
            if path == "/events":
                return self.events()
            asset = (STATIC / unquote(path.lstrip("/") or "index.html")).resolve()
            if STATIC.resolve() not in asset.parents or not asset.is_file():
                return self.reply(404, {"error": "Not found"})
            kind = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".icns": "image/x-icns"}.get(asset.suffix, "application/octet-stream")
            self.reply(200, asset.read_bytes(), kind)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.reply(500, {"error": str(exc)[:500]})

    def events(self):
        try:
            cursor = int(self.headers.get("Last-Event-ID", "0"))
        except ValueError:
            cursor = 0
        listener = self.app.listen(cursor)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            while not self.app.closed:
                try:
                    event = listener.get(timeout=15)
                    body = f"id: {event['id']}\ndata: {json.dumps(event, default=str)}\n\n".encode()
                except queue.Empty:
                    body = b": keepalive\n\n"
                self.wfile.write(body)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.app.unlisten(listener)

    def do_POST(self):
        if not self.trusted(mutation=True):
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self.reply(413, {"error": "Invalid request size"})
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            path = urlsplit(self.path).path
            if path in {"/say", "/api/chat"}:
                value = self.app.submit(data.get("text"))
            elif path in {"/interrupt", "/api/stop"}:
                value = self.app.stop()
            elif path == "/api/start":
                value = self.app.start()
            elif path == "/api/topic":
                value = self.app.reset()
            elif path == "/api/settings":
                value = self.app.apply(data)
            elif path == "/api/avatar/settings":
                value = self.app.configure_avatar(data)
            elif path == "/api/appearance":
                value = self.app.appearance(data)
            elif path == "/api/credentials":
                value = self.app.credential(data["name"], data["value"])
            elif path == "/api/models/discover":
                value = self.app.models(remote=True)
            elif path == "/api/memory":
                key = str(data["key"])
                if data.get("delete"):
                    memory.forget(key)
                else:
                    memory.remember(key, str(data["value"]), source="user")
                value = {"ok": True}
            elif path == "/api/skills":
                value = self.app.save_skill(data["name"], data["content"])
            elif path == "/api/integrations/test":
                value = self.app.integrations.request(data["name"])
            elif path == "/api/tasks/cancel":
                task_id = data["id"]
                if task_id in self.app.requests:
                    self.app.requests[task_id].set()
                if self.app.runtime and self.app.runtime.helpers:
                    self.app.runtime.helpers.cancel(task_id=task_id)
                value = {"ok": True}
            else:
                return self.reply(404, {"error": "Not found"})
            self.reply(200, value)
        except BusyError as exc:
            self.reply(409, {"error": str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(422, {"error": str(exc)[:1000]})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.reply(500, {"error": str(exc)[:500]})


def create_server(operator, port=8791):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.operator = operator
    return server


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--start", action="store_true", help="Start the configured model immediately")
    ap.add_argument("--model", default=None, help="Override the configured provider model id")
    ap.add_argument("--hearing", default=None, help="Override the configured speech recognition model")
    args = ap.parse_args(argv)
    operator = Operator(args.state_dir, background=False)
    if args.model:
        operator.settings.agent.model = args.model
    if args.hearing:
        operator.settings.voice.hearing = args.hearing
    server = create_server(operator, args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Jaeger Agent: {url}", flush=True)
    if args.start:
        operator.start()
    if not args.no_open:
        threading.Timer(.5, lambda: webbrowser.open(url)).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        operator.run()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        operator.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
