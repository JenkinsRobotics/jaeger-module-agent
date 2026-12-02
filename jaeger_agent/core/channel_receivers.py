"""Network listeners only; callbacks persist input, never run a model here."""
import asyncio
import os
import threading
import time

from .telegram_transport import call


def telegram_message(update):
    msg = update.get("message") or {}
    author = msg.get("from") or {}
    if author.get("is_bot") or not isinstance(msg.get("text"), str):
        return None
    return {"id": str(update["update_id"]), "chat": str(msg.get("chat", {}).get("id", "")),
            "user": str(author.get("id", "")), "text": msg["text"], "at": msg.get("date", 0),
            "direct": msg.get("chat", {}).get("type") == "private", "topic": str(msg.get("message_thread_id", ""))}


class TelegramReceiver:
    def __init__(self, cfg, key, store, accept, status):
        self.cfg, self.key, self.store = cfg, key, store
        self.accept, self.status = accept, status
        self.stop_event = threading.Event()
        self.since = time.time()
        self.thread = threading.Thread(target=self.run, name=f"telegram-{cfg.name}", daemon=True)

    def start(self):
        self.thread.start()

    def poll(self):
        result = call(self.cfg, "getUpdates", {"offset": self.store.cursor(self.key), "timeout": 10,
                                               "limit": 50, "allowed_updates": ["message"]}, timeout=15)
        if not result["ok"]:
            raise ValueError(result["error"])
        updates = result.get("result")
        if not isinstance(updates, list):
            raise ValueError("Invalid Telegram updates response")
        for update in updates:
            if self.stop_event.is_set():
                break
            message = telegram_message(update)
            # New activations only accept messages sent while this listener is on.
            # Already accepted work is retained in the durable inbox across restarts.
            if message and message["at"] >= int(self.since) and not self.accept(message):
                raise ValueError("Incoming queue is full; Telegram will retry this message")
            self.store.cursor(self.key, int(update["update_id"]) + 1)
        self.status("Listening", "")

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.poll()
            except Exception as exc:
                # Only our fixed messages are surfaced; never an HTTP exception URL.
                self.status("Connection error", str(exc) if isinstance(exc, ValueError) else "Telegram listener failed")
                self.stop_event.wait(15)

    def stop(self):
        self.stop_event.set()


class DiscordReceiver:
    def __init__(self, cfg, key, store, accept, status):
        self.cfg, self.accept, self.status = cfg, accept, status
        self.loop = self.client = None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name=f"discord-{cfg.name}", daemon=True)

    def start(self):
        self.thread.start()

    def run(self):
        try:
            import discord
        except ImportError:
            self.status("Setup required", "Install jaeger-agent[messaging] for Discord two-way chat")
            return

        async def listen():
            self.loop = asyncio.get_running_loop()
            intents = discord.Intents.none()
            intents.guilds = intents.messages = intents.message_content = True
            self.client = client = discord.Client(intents=intents)

            @client.event
            async def on_ready():
                self.status("Listening", "")

            @client.event
            async def on_disconnect():
                self.status("Reconnecting", "")

            @client.event
            async def on_message(message):
                if self.stop_event.is_set() or message.author.bot:
                    return
                direct = isinstance(message.channel, discord.DMChannel)
                if not direct and client.user not in message.mentions:
                    return
                content = message.content.replace(f"<@{client.user.id}>", "").replace(f"<@!{client.user.id}>", "").strip()
                accepted = self.accept({"id": str(message.id), "chat": str(message.channel.id),
                                        "user": str(message.author.id), "text": content,
                                        "at": message.created_at.timestamp(), "direct": direct, "topic": ""})
                if not accepted:
                    self.status("Queue full", "Incoming message was not queued; send it again when work finishes")

            async with client:
                if not self.stop_event.is_set():
                    await client.start(os.environ.get(self.cfg.token_env, ""))

        try:
            asyncio.run(listen())
        except Exception:
            self.status("Connection error", "Discord listener stopped; check the token, Message Content intent and bot access. Reconnection will be retried.")

    def stop(self):
        self.stop_event.set()
        if self.loop and self.client and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.client.close(), self.loop)
