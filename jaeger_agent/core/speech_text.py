"""A line as a voice should say it: what a reader skims and a voice would spell out.

    as_spoken("See https://docs.example.com/guide, it costs $5.50 and x >= 3")
    -> "See docs dot example dot com, it costs 5 dollars and 50 cents and x greater than or equal to 3"

Only the words handed to the voice change; the caption and the conversation keep what was written.
Ported from Jaeger AI (jaeger_realtime/speech_prep.py, to_speech_text) on December 6, 2026. Its tag,
stage-direction and emphasis handling stayed there: core/outputs.py already does those.
"""
import re
from urllib.parse import urlsplit

_CODE = re.compile(r"```[\w-]*\n.*?```", re.DOTALL)
_LINK = re.compile(r"\[([^\]]+)\]\((?:https?://|/|\.)[^)]*\)")     # [words](where): the words
_URL = re.compile(r"https?://[^\s)>\]]*[^\s)>\].,;:!?]")       # not the comma or full stop after it
_PATH = re.compile(r"(?<![A-Za-z0-9:/])(?:\.{1,2}/|[A-Za-z0-9_-]+/)[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8}\b")
_MONEY = re.compile(r"\$(\d+)(?:\.(\d{1,2}))?\b")
# ponytail: English words and dollars only; a table per language when a voice speaks another.
_SIGNS = ((">=", " greater than or equal to "), ("<=", " less than or equal to "), ("!=", " not equal to "),
          ("=>", " implies "), ("->", " to "))


def _site(match):
    host = (urlsplit(match.group(0)).hostname or "").removeprefix("www.")
    return host.replace(".", " dot ") if host else "a link"


def _path(match):
    return match.group(0).lstrip("./").replace("/", " slash ").replace(".", " dot ")


def _money(match):
    dollars, cents = match.group(1), match.group(2)
    said = f"{dollars} {'dollar' if dollars == '1' else 'dollars'}"
    return f"{said} and {int(cents)} cents" if cents and int(cents) else said


def as_spoken(text: str) -> str:
    """``text`` with its code blocks, links, paths, prices and comparison signs as words. Text with none
    of them comes back unchanged, spacing and all."""
    if not any(sign in text for sign in ("```", "://", "/", "$", "=", "->")):
        return text
    out = _CODE.sub(" (there is code here) ", text)
    out = _URL.sub(_site, _LINK.sub(r"\1", out))
    out = _MONEY.sub(_money, _PATH.sub(_path, out))
    for sign, words in _SIGNS:
        out = out.replace(sign, words)
    return " ".join(out.split()) if out != text else text
