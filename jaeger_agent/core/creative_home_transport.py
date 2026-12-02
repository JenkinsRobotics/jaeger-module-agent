"""Native Home Assistant REST and fal queue adapters with explicit scopes.

Contracts: developers.home-assistant.io/docs/api/rest/ and
fal.ai/docs/documentation/model-apis/inference/queue. No listeners or agents.
"""

import os
import re
import requests


def tool(name, description, properties, required=()):
    return {
        "name": name,
        "description": description,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
    }


def catalog(cfg):
    string = {"type": "string"}
    entity = {"type": "string", "enum": cfg.allowed_targets}
    if cfg.transport == "homeassistant":
        return [
            tool("list_entities", "Read the explicitly allowed entities.", {}),
            tool("get_state", "Read one allowed entity.", {"entity": entity}, ["entity"]),
            tool(
                "call_service",
                "Call an allowed service on one allowed entity.",
                {
                    "entity": entity,
                    "service": {"type": "string", "enum": cfg.allowed_services},
                    "data": {"type": "object"},
                },
                ["entity", "service"],
            ),
        ]
    return [
        tool(
            "submit",
            "Submit a paid generation to an allowed fal model. Save the request_id for later status/result calls.",
            {"model": entity, "input": {"type": "object"}},
            ["model", "input"],
        ),
        *[
            tool(
                action,
                f"{action.title()} a previously submitted fal generation.",
                {"model": entity, "request_id": string},
                ["model", "request_id"],
            )
            for action in ("status", "result", "cancel")
        ],
    ]


def _http(cfg, method, url, payload=None, params=None):
    token = os.environ.get(cfg.token_env, "")
    if not token:
        raise ValueError(f"Credential environment variable {cfg.token_env} is not set")
    try:
        response = requests.request(
            method,
            url,
            json=payload,
            params=params,
            headers={"Authorization": ("Key " if cfg.transport == "fal" else "Bearer ") + token},
            timeout=cfg.timeout_s,
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300:
            raise ValueError(f"Service returned HTTP {response.status_code}")
        return response.json()
    except requests.RequestException:
        raise ValueError("Service could not be reached") from None


def request(cfg, tool=None, arguments=None):
    args = arguments or {}
    known = {t["name"]: t for t in catalog(cfg)}
    if tool is not None:
        if tool not in known:
            raise ValueError("Unknown integration tool")
        schema = known[tool]["schema"]
        if (
            not isinstance(args, dict)
            or set(args) - set(schema["properties"])
            or set(schema["required"]) - set(args)
        ):
            raise ValueError("Use the tool's declared arguments")
    if cfg.transport == "homeassistant":
        base = cfg.url.rstrip("/") + "/api"
        if tool is None:
            _http(cfg, "GET", base + "/")
            return {"ok": True, "tools": catalog(cfg)}
        if tool == "list_entities":
            result = _http(cfg, "GET", base + "/states")
            result = [e for e in result if e.get("entity_id") in cfg.allowed_targets]
        else:
            entity = args.get("entity")
            if entity not in cfg.allowed_targets:
                raise ValueError("Entity has no operator grant")
            if tool == "get_state":
                result = _http(cfg, "GET", base + "/states/" + entity)
            else:
                service = args.get("service")
                if service not in cfg.allowed_services:
                    raise ValueError("Service has no operator grant")
                data = args.get("data", {})
                if not isinstance(data, dict) or any(
                    k in data for k in ("entity_id", "area_id", "device_id", "target", "label_id")
                ):
                    raise ValueError("Service data cannot override the granted entity target")
                result = _http(
                    cfg,
                    "POST",
                    base + "/services/" + service.replace(".", "/"),
                    {**data, "entity_id": entity},
                )
        return {"ok": True, "output": result}
    if tool is None:
        if not cfg.allowed_targets:
            raise ValueError("Configure an allowed fal model endpoint before testing")
        _http(
            cfg,
            "GET",
            "https://api.fal.ai/v1/models/pricing",
            params={"endpoint_id": cfg.allowed_targets[0]},
        )
        return {"ok": True, "tools": catalog(cfg)}
    model = args.get("model")
    if model not in cfg.allowed_targets:
        raise ValueError("Model has no operator grant")
    if tool == "submit":
        payload = args.get("input")
        if not isinstance(payload, dict):
            raise ValueError("Model input must be an object")
        result = _http(cfg, "POST", cfg.url + "/" + model, payload)
    else:
        rid = args.get("request_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", rid):
            raise ValueError("Invalid fal request ID")
        # Queue tracking deliberately omits any endpoint subpath.
        base = cfg.url + "/" + "/".join(model.split("/")[:2]) + "/requests/" + rid
        result = _http(
            cfg,
            "PUT" if tool == "cancel" else "GET",
            base + ("" if tool == "result" else "/" + tool),
        )
    return {"ok": not bool(isinstance(result, dict) and result.get("error")), "output": result}
