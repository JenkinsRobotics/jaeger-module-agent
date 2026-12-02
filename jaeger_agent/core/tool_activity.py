"""Structured, bounded tool evidence, independent of any UI or model provider."""
from . import activity_files


def safe(value, limit=40000):
    from jaeger_os.core.safety.redact import redact_text
    left = [limit]
    nodes = [1200]
    def bound(item, depth=0):
        nodes[0] -= 1
        if left[0] <= 0 or nodes[0] <= 0 or depth > 8:
            return "[preview truncated]"
        if isinstance(item, dict):
            secrets = {"token", "secret", "password", "api_key", "apikey", "authorization", "access_token", "refresh_token", "client_secret"}
            result = {}
            for k, v in list(item.items())[:80]:
                if nodes[0] <= 0 or left[0] <= 0:
                    result["preview_note"] = "[preview truncated]"
                    break
                key = str(k)[:128]
                left[0] -= len(key)
                result[key] = "[redacted]" if str(k).lower() in secrets else bound(v, depth + 1)
            if len(item) > 80:
                result["preview_note"] = "[preview truncated]"
            return result
        if isinstance(item, (list, tuple)):
            result = []
            for v in item[:400]:
                if nodes[0] <= 0 or left[0] <= 0:
                    result.append("[preview truncated]")
                    break
                result.append(bound(v, depth + 1))
            if len(item) > 400:
                result.append("[preview truncated]")
            return result
        if item is None or isinstance(item, (bool, int, float)):
            return item
        text = redact_text(str(item))
        keep = min(left[0], 18000)
        left[0] -= min(len(text), keep)
        return text if len(text) <= keep else text[:keep] + "\n[preview truncated]"
    return bound(value)


class ToolActivity:
    def __init__(self, emit):
        self.emit = emit
        self.pending = {}

    def __call__(self, name, phase, data):
        key = data["call_id"]
        hidden = any(word in name.lower() for word in ("credential", "secret", "token"))
        if phase == "start":
            args = data.get("arguments") or {}
            if len(self.pending) >= 128:
                self.pending.pop(next(iter(self.pending)))
            self.pending[key] = {} if hidden else activity_files.begin(name, args if isinstance(args, dict) else {})
            record = {"call_id": key, "phase": phase, "arguments": "[credential details hidden]" if hidden else args}
        else:
            before = self.pending.pop(key, {})
            result = data.get("result")
            outcome = result if isinstance(result, dict) else {}
            failed = outcome.get("ok") is False or any(outcome.get(k) is False for k in
                ("written", "appended", "edited", "deleted", "moved", "copied")) or bool(outcome.get("error"))
            record = {"call_id": key, "phase": phase, "ok": not failed,
                      "elapsed_s": data.get("elapsed_s"),
                      "result": "[credential details hidden]" if hidden else result,
                      "files": [] if failed or outcome.get("duplicate_of") else activity_files.finish(before)}
        self.emit(name, safe(record))
