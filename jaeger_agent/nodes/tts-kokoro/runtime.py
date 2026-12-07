"""Voice node: speaks through whichever Jaeger module fills the ``tts`` slot.

No loader lives here.  Today the slot is filled by jaeger-kokoro-tts (MLX on
Apple Silicon, CUDA or CPU elsewhere); replacing the module replaces the voice.
"""
from __future__ import annotations

import inspect

from jaeger_agent.core.policy import KOKORO_LANG, KOKORO_VOICE, TTS_RATE


SHORT_CLIP_CHARS = 12


def _named(voice: str) -> tuple[str, str]:
    """``provider:voice`` as its two parts; a plain voice has no provider (the slot's own module)."""
    provider, colon, name = voice.partition(":")
    return (provider, name) if colon else ("", voice)


class MouthKokoro:
    def __init__(self) -> None:
        self.tts = None
        self.voice = KOKORO_VOICE
        self.info: dict[str, str] = {}      # module, version, model, compute
        self._opened = KOKORO_VOICE         # the voice the module was opened with: its own default
        self._short: dict[tuple, list] = {} # short clips by (voice, feeling, text), kept once made: "Oh," is instant the second time
        self._acts = False                  # the module's synth takes a feeling
        self.provider = ""                  # which voice system is open: "" is the slot's own module
        self._language = KOKORO_LANG

    def load(self, say=print, *, voice: str = KOKORO_VOICE,
             language: str = KOKORO_LANG) -> None:
        from jaeger_agent.core.parts import open_part

        say("loading voice…")
        provider, name = _named(voice)
        try:
            tts, info = open_part("tts", "open_voice", provider=provider, voice=name, language=language)
        except SystemExit as exc:
            # A language-asset downloader calling sys.exit would end the
            # host's boot thread without reporting anything.
            raise RuntimeError("the voice module could not be initialized") from exc
        # Only now is the voice before it let go: one that failed to open leaves it speaking.
        old, self.tts = self.tts, tts
        self.provider, self._language = provider, language
        self.voice = self._opened = name
        self._short = {}
        self.info = {**info, "model": name, **({"provider": provider} if provider else {})}
        self._acts = "feeling" in inspect.signature(self.tts.synth).parameters
        close = getattr(old, "close", None)
        if callable(close) and old is not tts:
            close()

    def sounds(self) -> list:
        """The sounds that are not words (laugh, giggle...) the voice module has real recordings of in the voice now set,
        written in a line as [laugh]; none when the module keeps no such bank."""
        names = getattr(getattr(self.tts, "sounds", None), "names", None)
        return list(names(self.voice)) if names else []

    @property
    def sample_rate(self) -> int:
        """The voice's own rate; nothing downstream assumes one."""
        return getattr(self.tts, "sample_rate", TTS_RATE)

    def set_voice(self, voice: str) -> None:
        """Speak as ``voice`` from now on — another character has the floor.
        The module stays loaded; only the voice it is asked for changes. A voice
        of another provider (``provider:voice``) opens that voice system in its
        place: the one part, nothing else."""
        provider, name = _named(voice)
        if provider != self.provider:
            return self.load(lambda _msg: None, voice=voice, language=self._language)
        self.voice = name
        self.info = {**self.info, "model": name}

    def synth(self, text: str, *, voice: str | None = None, feeling: str = ""):
        """Yield float32 mono chunks at the module's sample rate, in the set
        voice or, for this line only, in ``voice``. A chunk comes through as
        the module made it, so its lip marks (``chunk.marks``) come with it.
        ``feeling`` is how the line should sound (the name the character's
        body shows: "joy", "sad"); it goes to a module whose ``synth`` takes
        one, and what it does with the name is the module's and the
        character's business. Other modules read the line as before."""
        from jaeger_agent.core.speech_text import as_spoken
        text = as_spoken(text)              # a link, a path or a price as words; the caption keeps what was written
        if voice:                           # a line's own voice is one of the open provider's
            provider, name = _named(voice)
            if provider and provider != self.provider:
                raise ValueError(f"The '{provider}' voice system is not the one that is open")
            voice = name
        voice = voice or self.voice
        feeling = feeling if self._acts else ""
        key = (voice, feeling, text)
        if key in self._short:
            yield from self._short[key]
            return
        chunks = []
        # The module's own voice is asked for the old way, so a voice module
        # that takes no per-line voice still works until one is asked of it.
        options = {} if voice == self._opened else {"voice": voice}
        if feeling:
            options["feeling"] = feeling
        for chunk in self.tts.synth(text, **options):
            chunks.append(chunk)
            yield chunk
        # ponytail: 12 characters and 128 clips, as Jaeger Avatar's own voice
        # path keeps them; oldest out first. Raise both if longer openers recur.
        if len(text) <= SHORT_CLIP_CHARS:
            if len(self._short) >= 128:
                self._short.pop(next(iter(self._short)))
            self._short[key] = chunks


def build():
    return MouthKokoro()
