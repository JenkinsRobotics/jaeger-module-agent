"""The composer's next-message suggestion (next_prompt.py).

POST /api/chat/suggest {reply}   {suggestion}   ('' when there is none; never an error)
"""


def answer(screen, method, path, body):
    app = getattr(screen, "operator", None)
    if app is None or method != "POST" or path != "/api/chat/suggest":
        return None
    from ..next_prompt import suggest
    return 200, {"suggestion": suggest(app, body.get("reply"))}
