"""What the menu bar item says beside its icon: the user's chosen text, and whether the agent needs them.

Pure: native.py draws what this returns. `current` is work_status.current_work(), `state` is /api/state.
"""
import math

SHOWS = ("status", "name_status", "name", "queue", "cpu", "none")
SHORT = {"standby": "Ready", "working": "Working", "queued": "Queued", "starting": "Starting", "offline": "Offline"}


def needs_you(current, state):
    """The sentence for why a person is needed, or ''. Only states that stay stuck until someone acts."""
    if current.get("state") == "waiting":
        return current.get("label") or "Waiting for you"
    if state.get("status") == "error":
        return state.get("error") or "The agent could not start"
    return ""


def label(show, current, state, device, name, attention=True):
    """(text beside the icon, needs-you sentence, tooltip)."""
    status = SHORT.get(current.get("state"), "Offline" if state.get("status") == "offline" else "")
    need = needs_you(current, state)
    queued = (current.get("queued") or 0) + (current.get("helpers") or 0)
    cpu = device.get("cpu_percent")
    cpu = f"{cpu:.0f}%" if isinstance(cpu, (int, float)) and math.isfinite(cpu) else ""
    text = {"status": status, "name_status": f"{name} · {status}" if status else name, "name": name,
            "queue": str(queued) if queued else "", "cpu": cpu, "none": ""}.get(show, status)
    if need and attention:  # shown whatever text was chosen: this is the one thing the item must not hide
        text = f"{name} needs you" if show in {"name_status", "name"} else "Needs you"
    tooltip = " · ".join(part for part in (name, need or current.get("label") or status, current.get("detail") if not need else "",
                                           f"CPU {cpu}" if cpu else "") if part)
    return text, need, tooltip
