"""Character workspace: canonical pack editing and explicit persona application."""

import re

from ...body.character import manner, who
from ..robot import pack_document


def answer(app, method, path, body):
    found = re.fullmatch(r"/packs/([a-z0-9][a-z0-9_-]*)/(document|check|persona|activate)", path)
    if not found:
        return None
    try:
        folder = pack_document.folder_of(app.face.AVATARS, found[1])
        if found[2] in {"document", "check"}:
            if method == "GET":
                return 200, {**pack_document.read(folder), "chat_supported": bool(getattr(app, "operator", None))}
            if method == "POST":
                result = pack_document.save(folder, body.get("document"), body.get("revision"),
                                            app.root / ".jaeger/pack-backups", check_only=found[2] == "check")
                return 200, {**result, "chat_supported": bool(getattr(app, "operator", None))}
        if found[2] == "activate" and method == "POST":
            if getattr(app, "operator", None) is not None:
                from ..avatar_selection import select
                return 200, select(app, found[1], body)
            data = pack_document.read(folder)["document"]
            look = body.get("look") or data.get("default_representation")
            if look not in data["representations"]:
                raise ValueError("Choose an existing appearance")
            return 200, app.apply_settings({"player": {"avatar": f"{found[1]}/{look}"}}, force_avatar=True)
        if found[2] == "persona" and method == "POST":
            operator = getattr(app, "operator", None)
            if operator is None:
                raise ValueError("This host owns its character identity; apply its persona through the host.")
            data = pack_document.read(folder)
            if body.get("revision") != data["revision"]:
                raise pack_document.Conflict("Save or reload the character before applying its persona.")
            profile = data["document"]["profiles"].get(body.get("profile"))
            if profile is None:
                raise ValueError("Choose an existing character profile")
            sheet = profile["character"]
            prompt = who(sheet, sheet.get("name") or data["document"]["name"])
            prompt += "\n" + manner(sheet)
            patch = {"agent": {"system_prompt": prompt}}
            if body.get("voice") is True:
                voice = sheet.get("identity", {}).get("voice_id")
                if not isinstance(voice, str) or not voice.strip():
                    raise ValueError("This profile has no preferred voice ID")
                patch["voice"] = {"voice": voice}
            operator.configure_chat(patch)
            return 200, {"ok": True}
        return 405, {"error": "Method not supported"}
    except pack_document.Conflict as exc:
        return 409, {"error": str(exc)}
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, AttributeError) as exc:
        return 400, {"error": str(exc)}
