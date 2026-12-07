"""The composer's next-message suggestion: off by default, a side call, never an error."""
import threading
from types import SimpleNamespace

from jaeger_agent.ui import next_prompt
from jaeger_agent.ui.routes import suggest as route
from jaeger_agent.ui.settings import AppSettings


class Adapter:
    def __init__(self, content="Show me the diff", fail=False):
        self.content, self.fail, self.calls = content, fail, []

    def format_messages(self, messages, tools, system):
        return {"messages": messages, "tools": tools, "system": system}

    def call(self, formatted, interrupt_event, **options):
        self.calls.append((formatted, interrupt_event, options))
        if self.fail:
            raise RuntimeError("model is gone")
        return self.content

    def parse_response(self, raw):
        return {"role": "assistant", "content": raw}


def screen(adapter, *, enabled=True, status="ready"):
    app = SimpleNamespace(settings=SimpleNamespace(app=AppSettings(suggest_next_message=enabled)),
                          status=status, runtime=adapter and SimpleNamespace(adapter=adapter))
    return SimpleNamespace(operator=app)


def ask(found, reply="All tests pass."):
    return route.answer(found, "POST", "/api/chat/suggest", {"reply": reply, "?": {}})


def test_off_by_default_and_makes_no_model_call():
    assert AppSettings().suggest_next_message is False
    adapter = Adapter()
    assert ask(screen(adapter, enabled=False)) == (200, {"suggestion": ""})
    assert not adapter.calls


def test_suggests_through_a_tool_free_side_call():
    adapter = Adapter('"Show me the diff"\n')
    found = screen(adapter)
    assert ask(found, "x" * 5000) == (200, {"suggestion": "Show me the diff"})
    formatted, cancel, options = adapter.calls[0]
    assert formatted["tools"] == [] and len(formatted["messages"]) == 1
    assert len(formatted["messages"][0]["content"]) < 1900        # only the reply's tail is sent
    assert isinstance(cancel, threading.Event) and options == {"max_tokens": 60}
    assert not hasattr(found.operator, "store")                   # nothing but the adapter is touched


def test_gives_nothing_rather_than_an_error():
    assert ask(screen(Adapter(fail=True))) == (200, {"suggestion": ""})
    assert ask(screen(Adapter("x" * 300))) == (200, {"suggestion": ""})
    assert ask(screen(Adapter({"not": "text"}))) == (200, {"suggestion": ""})
    working = Adapter()
    assert ask(screen(working, status="working")) == (200, {"suggestion": ""}) and not working.calls
    assert ask(screen(None)) == (200, {"suggestion": ""})         # no runtime yet
    assert ask(screen(Adapter()), reply=None) == (200, {"suggestion": ""})
    assert next_prompt._one.acquire(blocking=False)               # the lock is released after a failure
    next_prompt._one.release()


def test_stops_when_a_turn_starts():
    class Slow(Adapter):
        def call(self, formatted, interrupt_event, **options):
            found.operator.status = "working"
            assert interrupt_event.wait(2)
            raise RuntimeError("interrupted")
    found = screen(Slow())
    assert ask(found) == (200, {"suggestion": ""})


def test_other_paths_are_not_answered():
    assert route.answer(screen(Adapter()), "GET", "/api/chat/suggest", {"?": {}}) is None
    assert route.answer(SimpleNamespace(), "POST", "/api/chat/suggest", {"reply": "x"}) is None
