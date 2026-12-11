"""JaegerAgent operator application. Loopback HTTP around one primary runtime.

Run python -m jaeger_agent.ui. Configuration opens even when no model is
installed; model loading never blocks the settings or device pages.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote, parse_qsl
import mimetypes
import shutil
from . import guard
from .replies import File, Bytes, Stream
import webbrowser

from .service import Operator, BusyError
from ..memory import memory

STATIC = Path(__file__).parent / "static"
MAX_BODY = 256_000


class OperatorHTTPServer(ThreadingHTTPServer):
    # Main, menu and Quick Ask load together and keep SSE connections open.
    # The default five pending sockets can reset their initial request burst.
    request_queue_size = 128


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
        why = guard.refused(self.headers, self.server.server_address[1])
        if why:
            self.reply(403, {'error': why})
            return False
        if mutation and (self.headers.get("X-Jaeger-Request") != "1" or
                         self.headers.get("Content-Type", "").split(";")[0] != "application/json"):
            self.reply(403, {"error": "Expected a Jaeger JSON request"})
            return False
        return True

    def route(self, method, path, body):
        screen = getattr(self.server, 'screen', None)
        if screen is None or (path == '/health' and self.app is not None):
            return False
        from . import routes
        request = {**body, '?': dict(parse_qsl(urlsplit(self.path).query))}
        found = routes.answer(screen, method, path, request)
        if found is None:
            return False
        self.route_reply(*found)
        return True

    def route_reply(self, code, value):
        if isinstance(value, File):
            with value.path.open('rb') as stream:
                self.send_response(code)
                self.send_header('Content-Type', value.kind or mimetypes.guess_type(value.path.name)[0] or 'application/octet-stream')
                self.send_header('Content-Length', str(value.path.stat().st_size))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile, 64 * 1024)
        elif isinstance(value, Bytes):
            self.reply(code, value.data, value.kind)
        elif isinstance(value, Stream):
            self.send_response(code)
            self.send_header('Content-Type', value.kind)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                for chunk in value.chunks:
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                close = getattr(value.chunks, 'close', None)
                if close:
                    close()
                self.close_connection = True
        else:
            self.reply(code, value)

    def do_GET(self):
        if not self.trusted():
            return
        path = urlsplit(self.path).path
        try:
            if self.route('GET', path, {}):
                return
            if self.app is not None:
                if path in {"/health", "/api/state"}:
                    return self.reply(200, self.app.snapshot())
                if path == "/api/settings":
                    return self.reply(200, self.app.settings.model_dump())
                if path == "/api/identity":
                    from .identity import catalog
                    return self.reply(200, list(catalog().values()))
                if path in {"/api/identity/app.png", "/api/identity/menu.png"}:
                    from .identity import image
                    from urllib.parse import parse_qs
                    key = parse_qs(urlsplit(self.path).query).get("icon", [None])[0]
                    return self.reply(200, image(self.app, Path(path).stem, key), "image/png")
                if path == "/api/avatar":
                    return self.reply(200, self.app.avatar.snapshot())
                if path == "/api/avatar/icon.png":
                    picture = self.app.avatar.thumbnail()
                    return self.reply(200 if picture else 204, picture or b"", "image/png")
                if path == "/api/avatar/tools":
                    return self.reply(200, self.app.avatar.tools())
                if path == "/api/activity":
                    return self.reply(200, self.app.activity())
                if path == "/api/conversation":
                    return self.reply(200, self.app.conversation())
                if path == "/api/conversation/export":
                    from .operator_conversations import export_conversation
                    session = dict(parse_qsl(urlsplit(self.path).query)).get("session")
                    return self.reply(200, export_conversation(self.app, session))
                if path == "/api/history":
                    return self.reply(200, self.app.store.history(self.app.session))
                if path == "/api/tasks":
                    return self.reply(200, self.app.store.tasks())
                if path == "/api/workspace/work":
                    return self.reply(200, self.app.work_snapshot())
                if path == "/api/workspace":
                    from .workspace_files import listing
                    return self.reply(200, {"folder": str(self.app.layout.workspace_dir), "files": listing(self.app.layout.workspace_dir)})
                if path == "/api/workspace/file":
                    from urllib.parse import parse_qs
                    from .workspace_files import read
                    return self.reply(200, read(self.app.layout.workspace_dir, parse_qs(urlsplit(self.path).query).get("path", [""])[0]))
                if path == "/api/workspace/download":
                    from urllib.parse import parse_qs, quote
                    from .workspace_files import resolve
                    file = resolve(self.app.layout.workspace_dir, parse_qs(urlsplit(self.path).query).get("path", [""])[0])
                    if not file.is_file():
                        raise ValueError("No such workspace file")
                    with file.open('rb') as stream:
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(file.name))
                        self.send_header('Content-Length', str(file.stat().st_size))
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('X-Content-Type-Options', 'nosniff')
                        self.end_headers()
                        shutil.copyfileobj(stream, self.wfile, 64 * 1024)
                    return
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
                    return self.reply(200, [{**c.model_dump(), **self.app.integrations.health.get(c.name, {}),
                                             "credential_configured": bool(c.token_env and os.environ.get(c.token_env)),
                                             "listener": self.app.channels.snapshot(c)}
                                            for c in self.app.settings.integrations])
                if path == "/events":
                    return self.events()
            asset = (STATIC / unquote(path.lstrip("/") or "index.html")).resolve()
            if STATIC.resolve() not in asset.parents or not asset.is_file():
                return self.reply(404, {"error": "Not found"})
            kind = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".icns": "image/x-icns"}.get(asset.suffix, "application/octet-stream")
            self.route_reply(200, File(asset, kind))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except ValueError as exc:
            self.reply(422, {"error": str(exc)[:500]})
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
            from . import routes
            path = urlsplit(self.path).path
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= routes.limit(path, 4_000_000 if path == "/api/chat/image" else MAX_BODY):   # a route may take more than the rest (routes.LIMITS)
                return self.reply(413, {"error": "Invalid request size"})
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            if self.route('POST', path, data):
                return
            if self.app is None:
                return self.reply(404, {'error': 'No such route'})
            if path in {"/say", "/api/chat"}:
                value = self.app.submit(data.get("text"), session=data.get("session"))
            elif path == "/api/chat/image":
                # A picture for the next turn, typed or spoken; "" takes it back.
                picture, engine = data.get("image"), self.app.engine
                if not isinstance(picture, str) or picture and not picture.startswith("data:image/"):
                    raise ValueError("image is a data:image/… URI, or empty to remove it")
                if engine is None or not hasattr(engine, "attach_image"):
                    raise ValueError("This agent is not running a model that sees pictures")
                if picture: engine.attach_image(picture)
                else: engine._pending_image = None
                value = {"attached": bool(picture)}
            elif path == "/api/chat/steer":
                value = self.app.steer_chat(data)
            elif path == "/api/chat/queue":
                value = self.app.update_chat_queue(data)
            elif path in {"/interrupt", "/api/stop"}:
                value = self.app.stop()
            elif path == "/api/start":
                value = self.app.start()
            elif path == "/api/topic":
                value = self.app.reset()
            elif path == "/api/conversation/update":
                value = self.app.update_conversation(data)
            elif path == "/api/conversation/delete":
                value = self.app.delete_conversation(data.get("id"))
            elif path == "/api/conversation/select":
                value = self.app.select_conversation(data.get("session"))
            elif path == "/api/settings":
                value = self.app.apply(data)
            elif path == "/api/chat/settings":
                value = self.app.configure_chat(data)
            elif path == "/api/read":
                value = self.app.read_aloud(data.get("text"))
            elif path == "/api/dictate/cancel":
                self.app.dictation.cancel()
                value = {"recording": False}
            elif path in {"/api/dictate/start", "/api/dictate/stop"}:
                value = self.app.dictate(path.endswith("start"))
            elif path == "/api/avatar/view":
                value = self.app.avatar.frame(data)
            elif path == "/api/avatar/act":
                # gaze: [x, y] each -1..1 as the viewer sees it (a robot's capability server turns look_at into this)
                if data.get("op") not in {"emotion", "reaction", "action", "gaze"}:
                    raise ValueError("Expected an emotion, a reaction, an action or a gaze")
                gaze = data.get("value")
                if data["op"] == "gaze" and not (isinstance(gaze, list) and len(gaze) == 2 and
                                                 all(type(v) in (int, float) and -1 <= v <= 1 for v in gaze)):
                    raise ValueError("A gaze is [x, y], each from -1 to 1")
                value = self.app.avatar.control("act" if data["op"] == "action" else data["op"], data.get("value"))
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
                value = self.app.cancel_task(data["id"])
            elif path == "/api/workspace/file":
                from .workspace_files import write
                value = write(self.app.layout.workspace_dir, data.get("path"), data.get("text"), data.get("revision"))
                self.app.emit("work")
            elif path == "/api/workspace/goals":
                value = self.app.save_goal(data)
            elif path == "/api/workspace/goals/run":
                value = self.app.work_on_goal(data.get("id"), data.get("instruction", ""), data.get("session"))
            elif path == "/api/workspace/run":
                text = data.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 12000:
                    raise ValueError("Describe a task using 1–12000 characters")
                value = self.app.submit(text.strip() + "\n\nSave any deliverables under workspace/ using file tools when available. Report output file paths and any blockers.", session=data.get("session"))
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


def use_ui(folder):
    """Serve an app's own build of the pages from `folder` instead of the bundled one. Its `identity/` folder, if it
    has one with an icons.json, is where the app and menu bar icons come from."""
    global STATIC
    folder = Path(folder).expanduser().resolve()
    if not (folder / "index.html").is_file():
        raise ValueError(f"No index.html in {folder}")
    STATIC = folder
    if (folder / "identity/icons.json").is_file():
        from . import identity
        identity.ASSETS = folder / "identity"
        identity.catalog.cache_clear()


def create_server(operator, port=8791, *, screen=None):
    server = OperatorHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.operator = operator
    if screen is None and operator is not None:
        from .screen import operator_screen
        screen = operator_screen(operator)
    server.screen = screen
    return server


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--state-dir", type=Path, default=Path.home() / ".jaeger/agent")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--start", action="store_true", help="Start the configured model immediately")
    ap.add_argument("--runtime-factory", default=None, help="Installed backend package.module:factory; retains the standard Operator and UI")
    ap.add_argument("--model", default=None, help="Override the configured provider model id")
    ap.add_argument("--hearing", default=None, help="Override the configured speech recognition model")
    ap.add_argument("--project", type=Path, default=None, help="A robot project's folder: its packs, assets and avatar.toml (project.py)")
    ap.add_argument("--name", default=None, help="The robot's name in a new state folder")
    ap.add_argument("--ui", type=Path, default=None, help="Serve an app's own build of the pages from this folder")
    ap.add_argument("--routes", action="append", default=[], metavar="MODULE",
                    help="An importable module with the app's own routes (routes/__init__.py); may be given again")
    args = ap.parse_args(argv)
    if args.ui:
        use_ui(args.ui)                 # before settings are read: they name icons from it
    for name in args.routes:
        import importlib
        from . import routes
        routes.register(importlib.import_module(name))
    if args.project:
        from .project import seed
        seed(args.state_dir, args.project, args.name)
    from ..core.node import resolve_runtime_factory
    factory = resolve_runtime_factory(args.runtime_factory) if args.runtime_factory else None
    operator = Operator(args.state_dir, background=False, runtime_factory=factory)
    operator.project = args.project.expanduser().resolve() if args.project else None
    if args.model:
        operator.settings.agent.model = args.model
    if args.hearing:
        operator.settings.voice.hearing = args.hearing
    server = create_server(operator, args.port)
    args.port = server.server_address[1]
    from .updates import configure_host
    configure_host(operator, server.screen, args, argv)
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
