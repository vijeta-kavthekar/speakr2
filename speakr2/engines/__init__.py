"""Voice engines. Each is one adapter class; configs name them by their ``name``."""

from __future__ import annotations

from collections.abc import Callable

from speakr2.engines.base import Audio, Engine, EngineError, Limits, Voice

__all__ = ["ENGINES", "Audio", "Engine", "EngineError", "Limits", "Voice", "get_engine"]


def _kokoro() -> Engine:
    from speakr2.engines.kokoro import KokoroEngine

    return KokoroEngine()


def _fake() -> Engine:
    from speakr2.engines.fake import FakeEngine

    return FakeEngine()


#: Every engine a config can name. Adding an engine means adding one entry here.
ENGINES: dict[str, Callable[[], Engine]] = {"kokoro": _kokoro, "fake": _fake}

_made: dict[str, Engine] = {}


def get_engine(name: str) -> Engine:
    """The engine a config names, made once and then reused."""
    if name not in ENGINES:
        raise EngineError(f"unknown engine {name!r}; use one of: {', '.join(ENGINES)}")
    if name not in _made:
        _made[name] = ENGINES[name]()
    return _made[name]
