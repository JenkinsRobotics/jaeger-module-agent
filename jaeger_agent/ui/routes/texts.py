"""The editors' files (core/texts.py): motion scripts, scenes, bitmaps.

GET  /texts                      [{path, kind}]
GET  /texts/file?path=           {path, kind, text}
POST /texts/check {path, text}   {problem}   ('' when it is sound)
POST /texts/file  {path, text}   saved when it is sound; otherwise 400 with what is wrong
"""


def answer(app, method, path, body):
    if not (path == "/texts" or path.startswith("/texts/")):
        return None
    texts = app.texts
    try:
        if path == "/texts" and method == "GET":
            return 200, texts.editable()
        if path == "/texts/file" and method == "GET":
            name = body["?"].get("path", "")
            return 200, {"path": name, "kind": texts.kind_of(name), "text": texts.read(name)}
        if path == "/texts/check" and method == "POST":
            return 200, {"problem": texts.check(body.get("path"), body.get("text"))}
        if path == "/texts/file" and method == "POST":
            texts.write(body.get("path"), body.get("text"))
            return 200, {"path": body.get("path"), "kind": texts.kind_of(body.get("path"))}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    return 404, {"error": "No such route"}
