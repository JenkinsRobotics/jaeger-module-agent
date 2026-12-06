"""The agent's voice and hearing come from the Jaeger modules.

The agent has no speech loader of its own and no fallback copy.  It asks
JaegerOS which installed module fills a slot (``tts``, ``stt``) and opens
that, so a faster or different module reaches the agent by being installed.
"""
from __future__ import annotations

import re
import threading
from typing import Any

# ponytail: one lock for every hearing pass in the process (voice loop,
# preview, the listen tool). Per-model locks if two hearing models ever run
# side by side.
HEARING_LOCK = threading.Lock()

_shared: dict[tuple, Any] = {}
_shared_lock = threading.Lock()


_providers: dict[tuple[str, str], Any] = {}
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


def register_provider(slot: str, name: str, package: Any) -> None:
    """An app's own part for ``slot``, chosen by ``name``. ``package`` is anything with the slot's opener (for
    ``tts``: ``open_voice(*, voice, language, **more)`` returning a voice with ``synth(text)`` and ``sample_rate``).
    A voice setting of ``name:voice`` then opens it (docs/realtime_contract.md, "Voice providers"). Registering a
    name again replaces it; the part that is already open stays until the voice is next set."""
    if not _NAME.fullmatch(name):
        raise ValueError("A provider's name is lower-case letters, digits, - and _")
    _providers[(slot, name)] = package


def providers(slot: str) -> list[str]:
    """Every name ``provider`` may take for ``slot``: what apps registered, then the installed Jaeger modules."""
    found = [name for held, name in _providers if held == slot]
    try:
        from jaeger_os.core.modules import discover_modules

        found += [m.module for m in discover_modules().get(slot, []) if m.module not in found]
    except Exception:                 # no module can be listed: the registered ones still can
        pass
    return found


def _provider(slot: str, name: str) -> Any:
    package = _providers.get((slot, name))
    if package is None:
        try:
            import importlib

            from jaeger_os.core.modules import discover_modules

            for module in discover_modules().get(slot, []):
                if module.module == name:
                    package = importlib.import_module(module.factory.partition(":")[0])
        except Exception:
            package = None
    if package is None:
        raise RuntimeError(f"No '{slot}' provider is named '{name}'. Known: {', '.join(providers(slot)) or 'none'}.")
    return package


def open_part(slot: str, opener: str, *, shared: bool = False, provider: str = "",
              **options: Any) -> tuple[Any, dict[str, str]]:
    """Open whatever fills ``slot``; return it and where it came from.

    ``shared`` hands every caller with the same options the same part, so the
    process holds one copy of the model. ``provider`` names which part, among
    those an app registered and the installed modules; left empty it is the
    slot's first installed module, as before.
    """
    from jaeger_os.core.modules import resolve_slot_module

    package = _provider(slot, provider) if provider else resolve_slot_module(slot)
    open_ = getattr(package, opener, None)
    if open_ is None:
        raise RuntimeError(
            f"Nothing usable fills the '{slot}' slot: no installed Jaeger module "
            f"offers {opener}() (none installed, too old, or it failed to import). "
            "Install jaeger-agent[multimodal].")
    if shared:
        key = (open_, tuple(sorted(options.items())))
        with _shared_lock:
            if key not in _shared:
                _shared[key] = open_(**options)
            part = _shared[key]
    else:
        part = open_(**options)
    return part, {"module": getattr(package, "__name__", provider or type(package).__name__),
                  "version": getattr(package, "__version__", "unknown"),
                  "compute": getattr(part, "compute", "unknown")}
