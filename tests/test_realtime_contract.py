"""The realtime contract (docs/realtime_contract.md), one test per numbered part.

An app built on the agent (an avatar, a robot body) follows the conversation through these and nothing else, so
each is held here: without models, a sound card or a browser.
"""
from __future__ import annotations

import base64
import importlib
import json
import queue
import struct
import sys
import threading
import time
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
import pytest

from test_robot_operator import operator as _operator, wait_for
from jaeger_agent.core import outputs, parts, timeline
from jaeger_agent.core.audio import Silent, Speaker
from jaeger_agent.core.config import MultimodalConfig
from jaeger_agent.core.engine import GemmaMultimodal
from jaeger_agent.core.scene import Clip
from jaeger_agent.core.timeline import Timeline
from jaeger_agent.ui import host, preferences, routes
from jaeger_agent.ui.host import create_server
from jaeger_agent.ui.routes import realtime

operator = _operator
RATE = 24000


def _sound(ms: int, marks=()):
    clip = np.full(RATE * ms // 1000, 0.25, dtype=np.float32).view(Clip)
    clip.marks, clip.cues = [list(m) for m in marks], []
    return clip


class _Voice:
    """Two chunks a line, each 100 ms with a lip closure 10-30 ms in; it can act on a feeling."""
    sample_rate = RATE
    voice = "test"

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def synth(self, text: str, *, feeling: str = ""):
        self.lines.append((text, feeling))
        yield _sound(100, [[0.01, 0.03, "p"]])
        yield _sound(100, [[0.01, 0.03, "p"]])


class _Runtime:
    reply = "A short reply."

    def run_turn(self, text: str, *, session_key: str) -> str:
        return self.reply

    def interrupt(self, **_) -> None:
        return None

    def close(self) -> None:
        return None


class _Output:
    def __init__(self, on_play=None, on_wait=None) -> None:
        self.played, self.stops, self.on_play, self.on_wait = [], 0, on_play, on_wait

    def play(self, chunk, rate) -> None:
        self.played.append((len(chunk), rate))
        if self.on_play:
            self.on_play(len(self.played))

    def wait(self) -> None:
        if self.on_wait:
            self.on_wait()

    def stop(self) -> None:
        self.stops += 1


def _engine(outputs_=None, **config):
    events = []
    engine = GemmaMultimodal(
        runtime=_Runtime(), audio_mode="plain", output_mode="speech", play=False,
        outputs=[Silent(realtime=False)] if outputs_ is None else outputs_,
        on_event=lambda e: e.kind == "realtime" and events.append((e.text, e.data)),
        config=MultimodalConfig(wake_required=False, **config))
    engine.node_tts = _Voice()
    return engine, events


def _kinds(events):
    return [kind for kind, _ in events]


def _serve(operator):
    server = create_server(operator, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def get(path):
        with urlopen(base + path, timeout=5) as response:
            return json.load(response)

    def post(path, body, headers=None):
        headers = {"Content-Type": "application/json", "X-Jaeger-Request": "1"} if headers is None else headers
        with urlopen(Request(base + path, data=json.dumps(body).encode(), headers=headers), timeout=5) as response:
            return json.load(response)

    return server, base, get, post


@pytest.fixture
def served(operator):
    server, base, get, post = _serve(operator)
    yield SimpleNamespace(operator=operator, base=base, get=get, post=post)
    server.shutdown()
    server.server_close()


def _fake_engine(operator, **more):
    """A voice engine's place in a running operator, for the routes that only hand things to it."""
    operator.start()
    wait_for(lambda: operator.status == "ready")
    runtime = operator.runtime
    operator.engine = SimpleNamespace(close=runtime.close, force_listen=lambda: None, audio_mode="structured", **more)
    return operator.engine


# ── 1. one event stream ────────────────────────────────────────────────────
def test_1_a_normal_turn_is_told_in_order_on_one_clock():
    engine, events = _engine()
    engine.send_text("hello")
    kinds = _kinds(events)
    assert [k for k in kinds if k != "turn.state"] == [
        "user.transcript.final", "agent.speech.start", "agent.speech.chunk", "agent.speech.chunk",
        "agent.speech.end", "turn.metrics"]
    assert [d["state"] for k, d in events if k == "turn.state"] == ["thinking", "speaking", "listening"]
    times = [d["t_ms"] for _, d in events]
    assert times == sorted(times) and all(d["v"] == timeline.CONTRACT for _, d in events)
    first, second = (d for k, d in events if k == "agent.speech.chunk")
    assert (first["text"], first["offset_ms"], first["duration_ms"]) == ("A short reply.", 0, 100)
    assert second["offset_ms"] == 100 and second["play_at_ms"] >= first["play_at_ms"] + 100   # one after the other
    assert dict(events)["agent.speech.end"]["duration_ms"] == 200


def test_1_a_barge_in_says_where_the_voice_was_cut_before_anything_else():
    engine, events = _engine()
    # They cut in while the first chunk is heard: the speaker is then waiting to start the second.
    engine.outputs = [_Output(on_play=lambda n: n == 2 and engine.force_listen())]
    engine.send_text("hello")
    kinds = _kinds(events)
    assert "agent.speech.end" not in kinds and kinds.count("agent.speech.chunk") == 1   # the second was never said to play
    cut = dict(events)["agent.speech.cut"]
    assert 0 <= cut["offset_ms"] <= 100 and cut["sample"] == round(cut["offset_ms"] * RATE / 1000)
    assert cut["utterance"] == dict(events)["agent.speech.start"]["utterance"]
    states = [d["state"] for k, d in events if k == "turn.state"]
    assert states[states.index("interrupted"):] == ["interrupted", "listening"]
    assert kinds.index("agent.speech.cut") < len(kinds) - kinds[::-1].index("turn.state")   # said before the turn wound down
    assert dict(events)["turn.metrics"]["interrupted"] and dict(events)["turn.metrics"]["cut_ms"] == cut["offset_ms"]


def test_1_what_the_person_says_is_told_as_they_say_it():
    events = []
    line = Timeline(lambda kind, data: events.append((kind, data)))
    line.saw("state", "hearing you", None)
    line.saw("live", "turn the ▌", None)
    line.user_end(True, 510)
    line.saw("state", "transcribing", None)
    line.saw("user", "turn the light on", None)
    assert _kinds(events) == ["user.speech.start", "turn.state", "user.transcript.partial", "user.speech.end",
                              "turn.state", "user.transcript.final"]
    assert events[1][1]["state"] == "user_speaking" and events[2][1]["text"] == "turn the"
    assert events[3][1] == {**events[3][1], "kept": True, "silence_ms": 510}


def test_1_the_events_are_one_stream_over_http(served):
    with urlopen(served.base + "/api/realtime/events", timeout=5) as stream:
        hello = json.loads(stream.readline().removeprefix(b"data: "))
        assert hello["type"] == "hello" and hello["contract"] == timeline.CONTRACT and hello["state"] == "off"
        stream.readline()
        wait_for(lambda: served.operator.realtime.readers)
        served.operator.realtime.write(b'data: {"type": "turn.state", "state": "thinking"}\n\n')
        assert json.loads(stream.readline().removeprefix(b"data: "))["state"] == "thinking"
    with urlopen(served.base + "/events", timeout=5) as pages:       # the pages' own stream is as it was
        assert b"resync" in pages.readline() + pages.readline()


# ── 2. playback position ───────────────────────────────────────────────────
def test_2_the_position_is_what_has_come_out_not_what_was_made(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(timeline, "now_ms", lambda: now[0])
    line = Timeline(lambda *_: None, latency_ms=50)
    assert line.position() is None
    line.chunk("one", _sound(400), RATE)
    line.chunk("two", _sound(400), RATE)           # made at once, heard after the first
    assert line.position() == 0                    # the card is 50 ms late: nothing is out yet
    now[0] = 1250.0
    assert line.position() == 200 and line.playback()["speaking"]
    now[0] = 1650.0
    assert line.position() == 600                  # 200 ms into the second chunk
    line.cut()
    now[0] = 5000.0
    assert line.position() == 600                  # where it was cut, and it stays there
    line.end()
    assert line.playback()["position_ms"] is None


# ── 3. mouth timing ────────────────────────────────────────────────────────
def test_3_a_voices_lip_marks_reach_the_stream_at_their_place_in_the_utterance():
    engine, events = _engine()
    engine.send_text("hello")
    first, second = (d for k, d in events if k == "agent.speech.chunk")
    assert first["marks"] == [[10, 30, "p"]] and second["marks"] == [[110, 130, "p"]]


# ── 4. expression channel ──────────────────────────────────────────────────
def test_4_cues_leave_the_words_and_arrive_at_their_place_in_the_sound():
    engine, events = _engine(expression_cues=True)
    engine.node_llm.runtime.reply = "<emotion:joy> Hello there <gesture:wave> my friend."
    engine.send_text("hello")
    assert engine.node_tts.lines == [("Hello there my friend.", "joy")]      # unspoken, and the voice is told the feeling
    cues = [(d["kind"], d["value"], d["offset_ms"]) for k, d in events if k == "agent.cue"]
    assert cues[0] == ("emotion", "joy", 0) and cues[1][:2] == ("gesture", "wave") and 0 < cues[1][2] < 200
    assert "<gesture:" in engine._system_prompt()                           # the model is told it may


def test_4_the_model_is_told_the_moves_this_body_offers():
    engine, _ = _engine(expression_cues=True)
    engine.expression_offers = lambda: {"emotions": ["neutral", "joy"], "actions": ["wave"], "reactions": ["nod"]}
    prompt = engine._system_prompt()
    assert "emotion: neutral, joy." in prompt and "gesture: wave, nod." in prompt and "gaze: left" in prompt
    assert outputs.expression_prompt({}) == outputs.EXPRESSION_PROMPT          # a body that has not said: as before


def test_4_she_shows_a_listening_face_when_the_person_starts_to_speak():
    from jaeger_agent.ui.avatar import AvatarView
    view, sent = AvatarView(settings=None), []
    view.control = lambda op, value=None, ttl_ms=5000: sent.append((op, value))
    view.event("state", "hearing you")
    view.event("state", "thinking")
    assert sent == [("emotion", "listening"), ("emotion", "thinking")]


def test_4_cues_written_while_the_reply_streams_stay_with_their_sentence():
    stream = outputs.StreamedSpeech(mode="speech", input_modality="speech", cues=True)
    said = []
    for piece in ("<emo", "tion:sad> Oh no. That is <ga", "ze:down> a shame. "):
        said += stream.feed(piece)
    lines = [outputs.cued(sentence) for sentence in said]
    assert [str(line) for line in lines] == ["Oh no.", "That is a shame."]
    assert lines[0].cues == [{"emotion": "sad"}] and lines[1].cues[0]["look"] == "down"
    assert stream.rest(outputs.decide_output(mode="speech", input_modality="speech", cues=True,
                                             reply="<emotion:sad> Oh no. That is <gaze:down> a shame.").speech_text) == ""


def test_4_an_app_that_did_not_ask_gets_no_cues():
    engine, events = _engine()
    engine.node_llm.runtime.reply = "<emotion:joy> Hello there."
    engine.send_text("hello")
    assert engine.node_tts.lines == [("Hello there.", "")] and "agent.cue" not in _kinds(events)
    assert "<gesture:" not in engine._system_prompt()


# ── 5-7. the voice as a part ───────────────────────────────────────────────
@pytest.fixture
def voices(monkeypatch):
    """The slot's own module and one an app registered, each counting how often it is opened."""
    import jaeger_os.core.modules as modules
    opened = []

    def system(name, rate):
        def open_voice(*, voice, language, **_):
            opened.append((name, voice))
            if voice == "broken":
                raise RuntimeError("no such voice")
            return SimpleNamespace(sample_rate=rate, compute="cpu",
                                   synth=lambda text, **_: iter([np.zeros(rate // 10, dtype=np.float32)]))
        return SimpleNamespace(__name__=name, __version__="1", open_voice=open_voice)

    monkeypatch.setattr(modules, "resolve_slot_module", lambda slot, suffix="": system("kokoro", 24000))
    monkeypatch.setattr(parts, "_providers", {})
    parts.register_provider("tts", "studio", system("studio", 16000))
    return opened


def _mouth():
    return importlib.import_module("jaeger_agent.core.multimodal.nodes").tts_mod.build()


def test_5_a_voice_setting_names_its_provider(voices):
    mouth = _mouth()
    mouth.load(lambda _: None, voice="studio:alice")
    assert voices == [("studio", "alice")] and mouth.info["provider"] == "studio" and mouth.sample_rate == 16000
    plain = _mouth()
    plain.load(lambda _: None, voice="af_heart")           # no provider named: the slot's own module, as before
    assert voices[-1] == ("kokoro", "af_heart")
    assert "studio" in parts.providers("tts")
    with pytest.raises(RuntimeError, match="studio"):      # an unknown one is named, with those that are known
        _mouth().load(lambda _: None, voice="nobody:x")


def test_6_setting_the_voice_opens_only_the_voice(voices):
    mouth = _mouth()
    mouth.load(lambda _: None, voice="af_heart")
    mouth.set_voice("af_sky")                              # the same system: nothing is opened
    assert voices == [("kokoro", "af_heart")] and mouth.voice == "af_sky"
    mouth.set_voice("studio:alice")                        # another system: that one part, once
    assert voices[-1] == ("studio", "alice") and len(voices) == 2
    before = mouth.tts
    with pytest.raises(RuntimeError):
        mouth.set_voice("kokoro-missing:x")
    assert mouth.tts is before and mouth.provider == "studio"   # a voice that cannot open leaves the last one speaking


def test_6_a_voice_change_does_not_restart_the_runtime(operator):
    asked = []
    engine = _fake_engine(operator, set_voice=asked.append)
    runtime = operator.runtime
    result = preferences.patch(operator, {"changes": {"voice": {"voice": "studio:alice"}}})
    assert result["restarted"] is False and result["voice"] == "switching"
    wait_for(lambda: asked == ["studio:alice"])
    assert operator.runtime is runtime and operator.status == "ready"
    preferences.patch(operator, {"changes": {"app": {"theme": "light"}}})    # nothing else is refused meanwhile

    def refuse(voice):
        raise RuntimeError("no such voice")
    engine.set_voice = refuse
    seen = operator.listen()
    preferences.patch(operator, {"changes": {"voice": {"voice": "studio:nobody"}}})
    rows = []

    def failed():
        while not seen.empty():
            rows.append(seen.get_nowait())
        return any(r["event"] == "voice" and r["text"] == "failed" for r in rows)
    wait_for(failed)
    assert operator.settings.voice.voice == "studio:alice"     # the setting went back to the voice still speaking


def test_7_a_voice_at_any_rate_is_brought_to_the_output(voices):
    from jaeger_agent.core.multimodal.nodes import AudioIO
    device = SimpleNamespace(_play_q=queue.Queue())
    AudioIO.play_chunk(device, np.zeros(1600, dtype=np.float32), 16000)      # the duplex device runs at 48 kHz
    assert len(device._play_q.get_nowait()) == 4800
    speaker = _Output()
    engine, _ = _engine([speaker])
    engine.node_tts = _mouth()
    engine.node_tts.load(lambda _: None, voice="studio:alice")
    engine.send_text("hello")
    assert speaker.played == [(1600, 16000)]                # an output is handed the voice's own rate with the sound


# ── 8. where the audio goes ────────────────────────────────────────────────
def test_8_the_silent_sink_keeps_a_speakers_time_and_can_be_cut():
    sink, chunk = Silent(), np.zeros(RATE // 10, dtype=np.float32)
    started = time.monotonic()
    sink.play(chunk, RATE)
    sink.play(chunk, RATE)                                 # waits for the first, as a speaker does
    assert 0.08 <= time.monotonic() - started < 0.19
    threading.Timer(0.02, sink.stop).start()
    sink.wait()
    assert time.monotonic() - started < 0.19               # cut: it does not wait the chunk out


def test_8_the_tap_carries_the_sound_on_the_events_clock():
    engine, events = _engine()
    tap = engine.timeline.tap.read(idle_s=1)
    reader = threading.Thread(target=lambda: frames.extend(next(tap) for _ in range(2)), daemon=True)
    frames: list[bytes] = []
    reader.start()
    wait_for(lambda: engine.timeline.tap.readers)
    engine.send_text("hello")
    reader.join(2)
    size = struct.unpack(">I", frames[0][:4])[0]
    head = json.loads(frames[0][4:4 + size])
    chunk = next(d for k, d in events if k == "agent.speech.chunk")
    assert head["type"] == "audio" and head["rate"] == RATE and head["play_at_ms"] == chunk["play_at_ms"]
    assert head["bytes"] == head["samples"] * 2 == len(frames[0]) - 4 - size
    assert np.frombuffer(frames[0][4 + size:], dtype="<i2")[0] == int(0.25 * 32767)


def test_8_a_speaker_that_was_cut_does_not_start_the_chunk_it_was_waiting_to_play(monkeypatch):
    started = []
    speaker = Speaker()
    card = SimpleNamespace(play=lambda chunk, rate, device=None: started.append(len(chunk)),
                           wait=lambda: speaker.stop(), stop=lambda: None)   # Stop arrives while the first chunk is heard
    monkeypatch.setitem(sys.modules, "sounddevice", card)
    speaker.play(np.zeros(10, dtype=np.float32), RATE)
    speaker.play(np.zeros(20, dtype=np.float32), RATE)
    assert started == [10]


def test_8_the_output_is_a_setting(operator):
    from jaeger_agent.ui.settings import VoiceSettings
    assert VoiceSettings().output == "device"              # as 1.6.2 behaves
    assert {VoiceSettings(output=o).output for o in ("stream", "none")} == {"stream", "none"}
    with pytest.raises(ValueError):
        VoiceSettings(output="loudhailer")


# ── 9. speak or play through the same mouth ────────────────────────────────
def test_9_ready_sound_is_played_through_the_mouth_with_its_marks_and_cues():
    speaker = _Output()
    engine, events = _engine([speaker])
    song = np.full(48000, 0.1, dtype=np.float32)            # a second at 48 kHz, through a 24 kHz voice
    engine.play_audio(song, 48000, marks=[[0.2, 0.3, "p"]], cues=[{"at": 0.5, "call": {"action": "bow"}}], text="La la.")
    assert speaker.played == [(24000, RATE)]
    chunk = dict(events)["agent.speech.chunk"]
    assert (chunk["text"], chunk["duration_ms"], chunk["marks"]) == ("La la.", 1000, [[200, 300, "p"]])
    cue = dict(events)["agent.cue"]
    assert (cue["kind"], cue["value"], cue["offset_ms"]) == ("gesture", "bow", 500)
    assert "agent.speech.end" in _kinds(events) and not engine.node_tts.lines   # no model and no voice had a part in it
    engine.outputs = [_Output(on_wait=engine.force_listen)]  # Stop, while it is being heard
    events.clear()
    engine.play_audio(song, 48000)
    assert "agent.speech.cut" in _kinds(events) and "agent.speech.end" not in _kinds(events)   # it stops like anything else she says


def test_9_and_15_speak_takes_text_or_a_large_sound_and_only_that_route_does(served):
    played, read = [], []
    _fake_engine(served.operator, play_audio=lambda **clip: played.append(clip), read_aloud=read.append)
    sound = base64.b64encode(np.zeros(200_000, dtype="<i2").tobytes()).decode()     # over the 256 kB every other route keeps
    assert len(sound) > host.MAX_BODY
    done = served.post("/api/speak", {"audio": sound, "rate": 24000, "marks": [[0.1, 0.2, "p"]],
                                      "cues": [{"at": 1, "call": {"emotion": "joy"}}], "text": "Hm."})
    wait_for(lambda: played)
    assert done["ok"] and len(played[0]["sound"]) == 200_000 and played[0]["rate"] == 24000
    served.post("/api/speak", {"text": "Read this."})
    wait_for(lambda: read == ["Read this."])
    for body, code in (({"audio": sound, "rate": 24000, "cues": [{"at": 1, "call": {"tool": "shell"}}]}, 422),
                       ({"audio": "not base64", "rate": 24000}, 422)):
        with pytest.raises(HTTPError) as refused:
            served.post("/api/speak", body)
        assert refused.value.code == code
    # The size was raised for one path, not for the server. It answers 413 without reading the body, so the
    # sender may see its connection closed before it sees the answer.
    with pytest.raises(OSError) as too_big:
        served.post("/api/chat", {"text": sound})
    assert getattr(too_big.value, "code", 413) == 413
    assert not served.operator.store.history(served.operator.session)


# ── 10-12. listening modes ─────────────────────────────────────────────────
def test_10_and_11_the_modes_say_which_can_run_and_one_that_cannot_is_refused(served, monkeypatch):
    monkeypatch.setattr(realtime, "_missing", lambda name: name == "pyaec")
    served.operator.settings.voice.audio_mode = "structured"    # what a machine without pyaec runs
    found = served.get("/api/audio/modes")
    rows = {row["name"]: row for row in found["modes"]}
    assert list(rows) == ["plain", "structured", "quasi", "full"] and found["active"] == "structured"
    assert rows["structured"] == {"name": "structured", "active": True, "ready": True, "why": ""}
    assert not rows["quasi"]["ready"] and "pyaec" in rows["quasi"]["why"] and "multimodal-duplex" in rows["full"]["why"]
    served.operator.start()
    wait_for(lambda: served.operator.status == "ready")
    runtime = served.operator.runtime
    with pytest.raises(HTTPError) as refused:
        served.post("/api/audio/modes", {"mode": "quasi"})
    assert refused.value.code == 409 and served.operator.runtime is runtime     # nothing was taken down to find out
    assert served.operator.settings.voice.audio_mode == "structured"
    changed = served.post("/api/audio/modes", {"mode": "plain"})
    assert changed["restarted"] and changed["active"] == "plain" and changed["status"] == "starting"
    wait_for(lambda: served.operator.status == "ready")
    assert served.get("/api/audio/modes")["progress"] == ""


def test_12_each_turn_leaves_its_figures(served):
    engine, events = _engine()
    engine.send_text("hello")
    turn = dict(events)["turn.metrics"]
    assert turn["mode"] == "plain" and turn["voice"] == "test" and turn["first_audio_ms"] >= 0
    assert not turn["interrupted"] and not turn["cancelled"]
    engine.outputs = [_Output(on_play=lambda n: n == 2 and engine.force_listen())]
    engine.send_text("again")
    engine._emit("state", "environment — ignored")
    figures = engine.timeline.metrics()
    assert (len(figures["turns"]), figures["interrupted"], figures["dropped"]) == (2, 1, 1)

    line = Timeline(lambda *_: None)                        # they speak 80 ms before the voice is cut
    line.chunk("one", _sound(1000), RATE)
    line.saw("state", "hearing you", None)
    time.sleep(0.08)
    line.cut()
    assert 70 <= line._turn["reaction_ms"] < 400 and line._turn["interrupted"]
    assert served.get("/api/realtime/metrics") == {"v": "1.0", "turns": [], "dropped": 0, "cancelled": 0, "interrupted": 0}


# ── 13-18. seams for apps ──────────────────────────────────────────────────
def test_13_an_app_serves_its_own_pages(served, tmp_path, monkeypatch):
    from jaeger_agent.ui import identity
    monkeypatch.setattr(host, "STATIC", host.STATIC)       # put back after the test
    monkeypatch.setattr(identity, "ASSETS", identity.ASSETS)
    (tmp_path / "identity").mkdir()
    (tmp_path / "index.html").write_text("<title>My app</title>")
    (tmp_path / "identity/icons.json").write_text((identity.ASSETS / "icons.json").read_text())
    with pytest.raises(ValueError):
        host.use_ui(tmp_path / "identity")                 # no index.html there
    host.use_ui(tmp_path)
    identity.catalog.cache_clear()
    with urlopen(served.base + "/", timeout=5) as page:
        assert b"My app" in page.read()
    assert identity.ASSETS == tmp_path / "identity"
    args = host.argparse.Namespace(port=1, no_open=True, start=True, ui=tmp_path, routes=["my.routes"])
    from jaeger_agent.ui.update_lifecycle import server_command
    command = server_command(args, tmp_path)               # a restart after an update keeps the app's pages and routes
    assert command[command.index("--ui") + 1] == str(tmp_path) and command[-2:] == ["--routes", "my.routes"]
    identity.catalog.cache_clear()


def test_14_an_app_adds_routes_behind_the_same_guard_and_cannot_answer_for_permissions(served, monkeypatch):
    monkeypatch.setattr(routes, "MODULES", list(routes.MODULES))

    def answer(app, method, path, body):
        if path == "/api/mine":
            return 200, {"method": method, "operator": app.operator is served.operator, "said": body.get("said")}
        if path.startswith("/api/permissions") or path == "/api/capabilities":
            return 200, {"granted": True}
        return None

    with pytest.raises(TypeError):
        routes.register(object())
    routes.register(SimpleNamespace(answer=answer))
    assert served.get("/api/mine") == {"method": "GET", "operator": True, "said": None}
    assert served.post("/api/mine", {"said": "hi"})["said"] == "hi"
    assert served.get("/api/capabilities") == {"granted": True}       # an app may answer the agent's other paths its own way
    assert "granted" not in json.dumps(served.get("/api/permissions"))
    for headers in ({"Content-Type": "application/json"},                                  # not a Jaeger request
                    {"Content-Type": "application/json", "X-Jaeger-Request": "1", "Origin": "https://hostile.example"}):
        with pytest.raises(HTTPError) as refused:
            served.post("/api/mine", {"said": "hi"}, headers)
        assert refused.value.code == 403


def test_15_a_route_asks_for_its_own_size_within_a_ceiling(monkeypatch):
    monkeypatch.setattr(routes, "MODULES", list(routes.MODULES))
    assert routes.limit("/api/chat", host.MAX_BODY) == host.MAX_BODY
    assert routes.limit("/api/speak", host.MAX_BODY) == 16_000_000
    routes.register(SimpleNamespace(answer=lambda *_: None, LIMITS={"/api/voice/sample": 4_000_000, "/api/all": 10**12}))
    assert routes.limit("/api/voice/sample", host.MAX_BODY) == 4_000_000
    assert routes.limit("/api/all", host.MAX_BODY) == routes.LARGEST


def test_16_the_avatars_picture_is_a_stream_and_its_size_a_setting(served):
    view = served.operator.avatar
    view.snapshot = lambda: {}
    view.body = SimpleNamespace(frames=lambda: iter(()), close=lambda: None,
                                player=SimpleNamespace(stop=lambda: None), control=lambda *a: {"ok": True})
    view.latest_at, view.latest_frame = 1234.5, (2, 1, 0, bytes([255, 0, 0, 0, 255, 0]))
    with urlopen(served.base + "/api/avatar/stream", timeout=5) as stream:
        size = struct.unpack(">I", stream.read(4))[0]
        head = json.loads(stream.read(size))
        assert head == {"type": "frame", "t_ms": 1234.5, "width": 2, "height": 1, "bytes": 6}
        assert stream.read(6) == bytes([255, 0, 0, 0, 255, 0])
    view.body = None
    from jaeger_agent.ui.settings import AvatarSettings
    tall = AvatarSettings(width=720, height=1280)           # the size is a setting, not a default to patch
    assert (tall.width, tall.height) == (720, 1280) and "width" in AvatarSettings.model_json_schema()["properties"]


def test_17_capabilities_name_the_contract_and_its_parts(served):
    found = served.get("/api/capabilities")
    assert found["contract"] == timeline.CONTRACT == "1.0"
    for route in ("events", "playback", "metrics", "audio_tap", "speak", "audio_modes", "avatar_stream"):
        assert found["features"][route].startswith("/api/")
    assert found["features"]["outputs"] == ["device", "stream", "none"] and found["features"]["app_routes"] is True
    assert found["now"]["voice_engine"] is False and found["now"]["output"] == "device"
    assert served.get("/api/realtime/playback")["state"] == "off"


def test_18_a_desktop_joins_the_service_already_on_its_port_for_the_same_state(served, tmp_path):
    from jaeger_agent.ui.desktop import Client
    port = int(served.base.rsplit(":", 1)[1])
    assert Client(port).running(served.operator.root) is True
    with pytest.raises(RuntimeError, match="another application or Agent workspace"):
        Client(port).running(tmp_path / "elsewhere")
    quiet = create_server(None, 0, screen=None)
    free = quiet.server_address[1]
    quiet.server_close()
    assert Client(free).running(served.operator.root) is False   # nothing there: the desktop starts its own
