"""Messaging lifecycle and admission into the existing primary worker."""
import hashlib
import json
import os
import threading
import time

from ..core.channel_store import ChannelStore
from ..core.channel_receivers import TelegramReceiver, DiscordReceiver


def connection_key(cfg):
    return hashlib.sha256((cfg.transport + ":" + os.environ.get(cfg.token_env, "")).encode()).hexdigest()


def allowed(cfg, message):
    return (message.get("connection_key", connection_key(cfg)) == connection_key(cfg)
            and cfg.enabled and cfg.receive_messages and "send_message" in cfg.allowed_tools
            and message["user"] in cfg.allowed_users
            and (message["chat"] in cfg.allowed_channels
                 or cfg.transport == "discord" and message["direct"]))


class Channels:
    def __init__(self, app):
        self.app = app
        self.store = ChannelStore(app.layout.memory_dir / "channels.sqlite3")
        self.receivers, self.health, self.started = {}, {}, {}
        self.stop_event = threading.Event()
        self.lifecycle = threading.Lock()
        self.thread = None
        self.paused = False
        # Explicitly scoped sessions; never apply remote history or tool policy to local chat.
        self.sessions = {}

    def start(self):
        with self.lifecycle:
            if self.stop_event.is_set() or self.app.closed or self.thread:
                return
            self.thread = threading.Thread(target=self.watch, name="jaeger-channels", daemon=True)
            self.thread.start()

    def watch(self):
        while not self.stop_event.is_set():
            self.reconcile()
            from .channel_delivery import drain
            drain(self.app)
            self.stop_event.wait(1)

    def reconcile(self):
        with self.app.lock:
            configs = list(self.app.settings.integrations)
        desired = {}
        for cfg in configs:
            if not cfg.enabled or not cfg.receive_messages:
                continue
            secret = os.environ.get(cfg.token_env, "")
            key = connection_key(cfg)
            if not secret:
                self.health[cfg.name] = {"state": "Setup required", "error": f"Store {cfg.token_env} first"}
                continue
            if any(info[1] == key for info in desired.values()):
                self.health[cfg.name] = {"state": "Setup required", "error": "This bot already has a listener in another connection"}
                continue
            desired[cfg.name] = (cfg, key)
        for name, (signature, receiver) in list(self.receivers.items()):
            wanted = desired.get(name)
            failed = not receiver.thread.is_alive() and time.monotonic() - self.started.get(name, 0) > 30
            if not wanted or signature != (wanted[0].model_dump_json(), wanted[1]) or failed:
                receiver.stop()
                # Do not open a competing long poll while the previous call exits.
                if receiver.thread.is_alive():
                    continue
                del self.receivers[name]
        for name, (cfg, key) in desired.items():
            if name in self.receivers:
                continue
            self.health[name] = {"state": "Connecting", "error": ""}
            def status(state, error, name=name):
                self.health[name] = {"state": state, "error": error}
            receiver_type = TelegramReceiver if cfg.transport == "telegram" else DiscordReceiver
            receiver = receiver_type(cfg, key, self.store,
                                     lambda message, cfg=cfg, key=key: self.accept(cfg, key, message), status)
            self.receivers[name] = ((cfg.model_dump_json(), key), receiver)
            self.started[name] = time.monotonic()
            receiver.start()

    def accept(self, cfg, key, message):
        # Recheck the live grant: an old listener may still be closing after a save.
        current = self.app.integrations.configs.get(cfg.name)
        if self.app.closed or current != cfg or connection_key(cfg) != key or not allowed(cfg, message):
            return True
        text = message.get("text", "").strip()
        if not text or len(text) > 16000:
            return True
        message = {**message, "text": text, "connection_key": key}
        receipt = hashlib.sha256(f"{key}:{message['chat']}:{message['id']}".encode()).hexdigest()
        accepted = self.store.accept(receipt, cfg.name, message)
        if accepted:
            from .channel_commands import handle
            handle(self.app, cfg, receipt, message)
        return accepted

    def dispatch(self):
        app = self.app
        with app.lock:
            if app.closed or self.paused or app.requests or app.status != "ready":
                return False
            for row in self.store.pending():
                cfg = app.integrations.configs.get(row["connection"])
                message = json.loads(row["payload"])
                if not cfg or not allowed(cfg, message):
                    self.store.update(row["id"], "cancelled", error="Connection disabled or sender grant removed")
                    continue
                scope = f"{message['connection_key']}:{cfg.name}:{message['chat']}:{message['user']}:{message['topic']}:{cfg.remote_tools}"
                session = cfg.transport + ":" + hashlib.sha256(scope.encode()).hexdigest()[:32]
                self.sessions[session] = cfg.remote_tools
                from .operator_jobs import submit
                result = submit(app, message["text"], kind="channel", task_session=session,
                                    work_id=row["id"], work_source=cfg.transport)
                self.store.update(row["id"], "queued", request_id=result["request_id"])
                return True
        return False

    def filter_tools(self, session, tools):
        if session not in self.sessions:
            return tools
        if not self.sessions[session]:
            return []
        # Remote task approval cannot certify a new owner or disclose credentials.
        return [t for t in tools if t.name != "certify_admin"
                and not any(word in t.name.lower() for word in ("credential", "secret", "token"))]

    def snapshot(self, cfg):
        from .work_cadence import idle_reason
        status = self.health.get(cfg.name, {"state": "Waiting to connect", "error": ""})
        if not cfg.enabled or not cfg.receive_messages:
            status = {"state": "Off", "error": ""}
        deliveries = [{k: r[k] for k in ('id', 'status', 'purpose', 'error', 'created')}
                      for r in self.store.outbox.rows(cfg.name)][:10]
        return {**status, "deliveries": deliveries, "paused": self.paused, "waiting_for": idle_reason(self.app), **self.store.summary(cfg.name)}

    def close(self):
        with self.lifecycle:
            self.stop_event.set()
            thread = self.thread
        if thread:
            thread.join(timeout=2)
        for _, receiver in self.receivers.values():
            receiver.stop()

    def close_store(self):
        # HTTP calls time out within 15 seconds; receivers check stop before touching the store.
        # Keep the connection alive if a driver has not stopped yet.
        def finish():
            for _, receiver in self.receivers.values():
                receiver.thread.join(timeout=16)
            if all(not r.thread.is_alive() for _, r in self.receivers.values()):
                self.store.close()
        if any(r.thread.is_alive() for _, r in self.receivers.values()):
            threading.Thread(target=finish, daemon=True, name="channel-cleanup").start()
        else:
            finish()
