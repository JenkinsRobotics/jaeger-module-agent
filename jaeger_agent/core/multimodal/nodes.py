"""Resolve packaged speech/vision nodes once; no application dependencies."""
from __future__ import annotations
import importlib.util
import sys
from pathlib import Path
from typing import Any
HERE = Path(__file__).resolve().parents[2]




def _load_node(relative_path: str, name: str) -> Any:
    """Load a portable hyphen-named node folder without renaming it."""
    path = HERE / relative_path
    qualified = f"jaeger_agent.nodes.{name}"
    existing = sys.modules.get(qualified)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(qualified, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load multimodal node at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[qualified] = module
    spec.loader.exec_module(module)
    return module


dxr = _load_node("nodes/audio-duplex-io/runtime.py", "audio_duplex_io")
strm = _load_node("nodes/stt-streaming/runtime.py", "stt_streaming")
stt_mod = _load_node("nodes/stt-whisper/runtime.py", "stt_whisper")
vis_mod = _load_node("nodes/vision-mmproj/runtime.py", "vision_mmproj")
llm_mod = _load_node("nodes/llm-gemma/runtime.py", "llm_gemma")
tts_mod = _load_node("nodes/tts-kokoro/runtime.py", "tts_kokoro")

AudioIO = dxr.AudioIO
BargeMonitor = dxr.BargeMonitor
_agc_gain = dxr._agc_gain
DriftAnchor = strm.DriftAnchor
IncrementalTranscriber = strm.IncrementalTranscriber
StreamAnnotator = strm.StreamAnnotator
StreamGovernor = strm.StreamGovernor
UtteranceAggregator = strm.UtteranceAggregator
sentence_turn = strm.sentence_turn
