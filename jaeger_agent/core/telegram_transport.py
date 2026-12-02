"""Telegram Bot API wire calls. Never expose a token-bearing request URL."""
import os

import requests


def call(cfg, method, payload=None, *, timeout=None):
    token = os.environ.get(cfg.token_env, "")
    if not token:
        return {"ok": False, "error": f"Credential {cfg.token_env} is not set"}
    try:
        response = requests.request(
            "POST", f"https://api.telegram.org/bot{token}/{method}",
            json=payload or {}, timeout=timeout or cfg.timeout_s, allow_redirects=False,
        )
        if response.status_code == 409:
            return {"ok": False, "error": "Telegram has another poller or webhook. Stop the old bot listener before enabling this one."}
        if not 200 <= response.status_code < 300:
            return {"ok": False, "error": f"Telegram returned HTTP {response.status_code}"}
        data = response.json()
        if not isinstance(data, dict) or data.get("ok") is not True:
            return {"ok": False, "error": "Telegram rejected the request; check the bot token and chat access"}
        return {"ok": True, "result": data.get("result")}
    except (requests.RequestException, ValueError):
        return {"ok": False, "error": "Telegram could not be reached or returned an invalid response"}


def request(cfg, tool=None, arguments=None):
    from .messaging_transport import catalog
    if tool is None:
        result = call(cfg, "getMe")
        account = result.get("result")
        if not result["ok"]:
            return result
        if not isinstance(account, dict) or not account.get("id"):
            return {"ok": False, "error": "Telegram did not acknowledge the bot identity"}
        return {"ok": True, "tools": catalog(), "account": str(account.get("username", account["id"]))[:100]}
    args = arguments or {}
    channel, text = args.get("channel"), args.get("text")
    if tool != "send_message":
        raise ValueError("Unknown channel tool")
    if not isinstance(channel, str) or channel not in cfg.allowed_channels:
        raise ValueError("This chat ID has no operator grant")
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise ValueError("Message is empty or exceeds the service limit")
    payload = {"chat_id": channel, "text": text}
    if args.get("topic"):
        payload["message_thread_id"] = int(args["topic"])
    result = call(cfg, "sendMessage", payload)
    receipt = result.get("result")
    if not result["ok"]:
        return result
    if not isinstance(receipt, dict) or not receipt.get("message_id"):
        return {"ok": False, "error": "Telegram did not acknowledge the message"}
    return {"ok": True, "output": {"sent": True, "channel": channel, "message_id": str(receipt["message_id"])}}
