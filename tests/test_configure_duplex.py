"""Settings > continuous listening reaches the engine: configure_duplex and duplex_status. Model-free."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from jaeger_agent.core.engine import GemmaMultimodal
from jaeger_agent.core.multimodal import duplex, lifecycle
from jaeger_agent.core.policy import (
    EARLY_DECODE_MS, FRAME_MS, MIN_SPEECH_MS, SILENCE_HANGOVER_MS, SILERO_CLOSE_P, SILERO_OPEN_P,
)
from jaeger_agent.ui import operator_config
from jaeger_agent.ui.routes import realtime
from jaeger_agent.ui.settings import DuplexSettings, Settings


class _Runtime:
    def run_turn(self, text: str, *, session_key: str) -> str:
        return "ok"

    def close(self) -> None:
        return None


class _IO:
    gain = 1.0
    echo_cancellation = True


def _engine(audio_mode: str = "quasi", io: bool = True):
    engine = GemmaMultimodal(play=False, runtime=_Runtime(), audio_mode=audio_mode)
    if io:
        engine._io = _IO()
    return engine


def test_the_engine_knows_every_setting_and_starts_from_the_same_defaults() -> None:
    assert DuplexSettings().model_dump() == duplex.DEFAULTS


def test_the_settings_reach_the_listening_loop_in_quasi() -> None:
    engine = _engine()
    applied = engine.configure_duplex(DuplexSettings(
        method="dynamic", end_silence_ms=900, early_decode_ms=150, min_speech_ms=300, early_end_ms=420,
        start_percent=50, end_percent=20, duck_percent=40, aec=False, speculative_hearing=False).model_dump())
    assert applied["method"] == "dynamic" and engine._duplex["duck_percent"] == 40
    assert engine._hang == 900 // FRAME_MS and engine._early_at == 150 // FRAME_MS
    assert engine._minb == 300 // FRAME_MS and engine._early_end_at == 420 // FRAME_MS
    assert (engine._open_p, engine._close_p) == (0.5, 0.2)
    assert engine._io.echo_cancellation is False and engine._speculative is False


def test_structured_keeps_its_own_turn_timing() -> None:
    engine = _engine("structured", io=False)
    engine.configure_duplex(DuplexSettings(end_silence_ms=1500, early_end_ms=400, start_percent=80).model_dump())
    assert engine._hang == SILENCE_HANGOVER_MS // FRAME_MS
    assert engine._early_at == EARLY_DECODE_MS // FRAME_MS and engine._minb == MIN_SPEECH_MS // FRAME_MS
    assert (engine._open_p, engine._close_p) == (SILERO_OPEN_P, SILERO_CLOSE_P)
    assert engine._early_end_at == 400 // FRAME_MS                  # early end applies everywhere


def test_a_quasi_engine_that_falls_back_to_structured_drops_the_duplex_timing(monkeypatch) -> None:
    engine = _engine(io=False)
    engine.configure_duplex({"end_silence_ms": 1500})
    assert engine._hang == 1500 // FRAME_MS
    monkeypatch.setattr(lifecycle.dxr, "pyaec", None)
    lifecycle.open_duplex_device(engine)
    assert engine.audio_mode == "structured" and engine._hang == SILENCE_HANGOVER_MS // FRAME_MS


def test_a_partial_change_keeps_the_rest() -> None:
    engine = _engine()
    engine.configure_duplex({"method": "onset", "onset_ms": 90})
    engine.configure_duplex({"duck_percent": 10})
    assert engine._duplex["method"] == "onset" and engine._duplex["onset_ms"] == 90


@pytest.mark.parametrize("bad", [
    {"method": "shout"}, {"onset_ms": 5}, {"cut_after_ms": 900.5}, {"aec": "yes"},
    {"backchannels": "x" * 401}, {"camera": "sometimes"}, {"volume": 3},
])
def test_a_bad_setting_changes_nothing(bad) -> None:
    engine = _engine()
    before = dict(engine._duplex)
    with pytest.raises(ValueError):
        engine.configure_duplex(bad)
    assert engine._duplex == before


def test_status_for_the_settings_panel() -> None:
    engine = _engine()
    engine.configure_duplex({"method": "dynamic"})
    status = engine.duplex_status()
    assert status["supported"] is True and status["method"] == "dynamic" and status["microphone_active"]
    for key in ("packets", "capture_drops", "sequence_gaps", "interruptions", "ducks", "echo_cuts_blocked",
                "backchannels", "early_ends"):
        assert isinstance(status[key], int)
    assert "duck_percent" in status["applied"] and "camera" in status["not_applied"]
    engine._mic_muted.set()
    assert engine.duplex_status()["microphone_active"] is False
    plain = _engine("structured", io=False).duplex_status()
    assert plain["supported"] is False and "method" in plain["not_applied"] and "early_end_ms" in plain["applied"]


def test_the_route_serves_the_engines_status() -> None:
    engine = _engine()
    app = SimpleNamespace(operator=SimpleNamespace(engine=engine))
    code, body = realtime.answer(app, "GET", "/api/audio/duplex", {})
    assert code == 200 and body["supported"] is True


def test_a_settings_change_is_applied_live_without_a_restart(tmp_path) -> None:
    engine = _engine()
    applied: list = []
    real = engine.configure_duplex
    engine.configure_duplex = lambda options: applied.append(options) or real(options)
    operator = SimpleNamespace(
        lock=threading.Lock(), engine=engine, settings=Settings(), settings_path=tmp_path / "settings.json",
        emit=lambda *a, **k: None, snapshot=lambda: {},
        _idle=lambda: pytest.fail("a duplex change must not wait for idle or restart"),
        apply=lambda *_: pytest.fail("a duplex change must not restart the voice"))
    result = operator_config.configure_chat(operator, {"voice": {"duplex": {"method": "dynamic", "duck_percent": 10}}})
    assert result["restarted"] is False
    assert engine._duplex["method"] == "dynamic" and engine._duplex["duck_percent"] == 10
    assert applied and operator.settings.voice.duplex.method == "dynamic"
