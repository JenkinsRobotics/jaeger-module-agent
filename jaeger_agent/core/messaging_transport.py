"""Outbound Slack/Discord adapters. Identity checks never send a message."""

import os
import re

import requests


def catalog(discord=False):
    return [
        {
            "name": "send_message",
            "description": "Send a message to an explicitly allowed channel ID.",
            "schema": {
                "type": "object",
                "properties": {"channel": {"type": "string"}, "text": {"type": "string"},
                               **({"recipient_kind": {"type": "string", "enum": ["channel", "user"]}} if discord else {})},
                "required": ["channel", "text"],
                "additionalProperties": False,
            },
        }
    ]


def request(cfg, tool=None, arguments=None):
    token = os.environ.get(cfg.token_env, "")
    if not token:
        raise ValueError(f"Credential environment variable {cfg.token_env} is not set")
    discord = cfg.transport == "discord"
    headers = {"Authorization": ("Bot " if discord else "Bearer ") + token}
    if tool is None:
        method, url, payload = (
            ("GET", cfg.url + "/users/@me", None)
            if discord
            else ("POST", cfg.url + "/auth.test", {})
        )
    else:
        if tool != "send_message":
            raise ValueError("Unknown channel tool")
        args = arguments or {}
        channel, body = args.get("channel"), args.get("text")
        user = discord and args.get("recipient_kind") == "user"
        if not isinstance(channel, str) or channel not in (cfg.allowed_users if user else cfg.allowed_channels):
            raise ValueError("This channel ID has no operator grant")
        pattern = r"[0-9]{1,24}" if discord else r"[A-Za-z0-9]{1,100}"
        if not re.fullmatch(pattern, channel):
            raise ValueError("Invalid channel ID")
        if not isinstance(body, str) or not body.strip() or len(body) > (2000 if discord else 4000):
            raise ValueError("Message is empty or exceeds the service limit")
        if user:
            try:
                dm = requests.request("POST", cfg.url + "/users/@me/channels", json={"recipient_id": channel},
                                      headers=headers, timeout=cfg.timeout_s, allow_redirects=False)
                if not 200 <= dm.status_code < 300:
                    return {"ok": False, "error": f"Discord returned HTTP {dm.status_code} opening the DM"}
                channel = str(dm.json().get("id", ""))
                if not re.fullmatch(r"[0-9]{1,24}", channel):
                    return {"ok": False, "error": "Discord did not acknowledge the DM"}
            except (requests.RequestException, ValueError, AttributeError):
                return {"ok": False, "error": "Discord could not open the DM"}
        method = "POST"
        url = cfg.url + (f"/channels/{channel}/messages" if discord else "/chat.postMessage")
        payload = (
            {"content": body, "allowed_mentions": {"parse": []}}
            if discord
            else {"channel": channel, "text": body, "unfurl_links": False, "unfurl_media": False}
        )
    try:
        response = requests.request(
            method, url, json=payload, headers=headers, timeout=cfg.timeout_s, allow_redirects=False
        )
        if not 200 <= response.status_code < 300:
            return {
                "ok": False,
                "error": f"{cfg.transport.title()} returned HTTP {response.status_code}",
            }
        data = response.json()
    except (requests.RequestException, ValueError):
        return {
            "ok": False,
            "error": "The service could not be reached or returned an invalid response",
        }
    if not isinstance(data, dict):
        return {"ok": False, "error": "Invalid service response"}
    if not discord and data.get("ok") is not True:
        return {"ok": False, "error": "Slack rejected the request; check the credential and scopes"}
    if discord and not data.get("id") or tool is not None and not discord and not data.get("ts"):
        return {"ok": False, "error": "Service did not acknowledge the request"}
    if tool is None:
        return {
            "ok": True,
            "tools": catalog(discord),
            "account": str(data.get("username") if discord else data.get("user", ""))[:100],
        }
    return {
        "ok": True,
        "output": {
            "sent": True,
            "channel": channel,
            "message_id": str(data.get("id") if discord else data.get("ts", "")),
        },
    }
