"""Is this text a sound file of its kind? Each kind is checked by the reader that will play it.

check("bitmap", "wink.json", text)  ->  '' when it is sound, otherwise the first thing wrong with it, as a sentence
"""

import json

LARGEST = 200_000  # bytes


def check(kind, name, text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > LARGEST:
        return "The text is too long to be one of these files"
    try:
        if kind == "bitmap":
            data = json.loads(text)
            w, h, rows = data.get("width"), data.get("height"), data.get("data")
            per_row = (w + 7) // 8 if isinstance(w, int) and w > 0 else 0
            if (
                data.get("type") != "monochrome_packed"
                or not per_row
                or not isinstance(h, int)
                or h <= 0
            ):
                return 'A bitmap is {"type": "monochrome_packed", "width", "height", "data"}'
            if (
                not isinstance(rows, list)
                or len(rows) != per_row * h
                or not all(isinstance(b, int) and 0 <= b <= 255 for b in rows)
            ):
                return f"A {w} x {h} bitmap has {per_row * h} bytes of data, each 0 to 255"
        elif kind == "mscript":
            from ...core.parts import open_part

            open_part("animation", "validate_script", text=text)
        elif kind == "scene":
            from jaeger_agent.core.scene import beats

            beats(text)
    except Exception as exc:  # noqa: BLE001  whatever the format's own reader says is the answer
        return str(exc) or type(exc).__name__
    return ""
