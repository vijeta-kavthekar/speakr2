"""The voice engine interface: list voices, speak a line, report limits.

Every engine is one adapter class. Speakr2 calls :meth:`Engine.say`, which splits
long text at sentence ends, asks the engine to speak each piece, and joins the
pieces with a short pause. An engine only implements :meth:`Engine.speak`.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from speakr2.lexicon import Lexicon

__all__ = ["Audio", "Engine", "EngineError", "Limits", "Voice", "split_sentences"]

Samples = NDArray[np.float32]


class EngineError(Exception):
    """An engine cannot be set up or cannot speak a line."""


@dataclass(frozen=True)
class Voice:
    id: str
    #: Language code the voice speaks, as used in configs: "en", "hi", "es".
    lang: str
    description: str = ""


@dataclass(frozen=True)
class Limits:
    #: Longest text, in characters, the engine reads well in one go.
    max_chars: int
    sample_rate: int


@dataclass(frozen=True)
class Audio:
    """Float samples between -1 and 1: one row per frame, and a column per channel if stereo.

    Engines always return mono (one dimension). Recipes are assembled in the project's
    channels, so stereo audio has the shape ``(frames, 2)``.
    """

    samples: Samples
    sample_rate: int

    @property
    def seconds(self) -> float:
        return len(self.samples) / self.sample_rate


#: Pause between the pieces of a long line, in seconds.
JOIN_PAUSE = 0.25

_SENTENCE_END = re.compile(r"(?<=[.!?।…])[\"'”’)»]*\s+")


def split_sentences(text: str, max_chars: int) -> list[str]:
    """Split text at sentence ends into pieces of at most ``max_chars`` where possible.

    A single sentence longer than ``max_chars`` is kept whole: cutting mid-sentence
    sounds worse than reading a long sentence.
    """
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return [text] if text else []
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    if current:
        pieces.append(current)
    return pieces


class Engine(ABC):
    """A text-to-speech engine. Subclasses set ``name`` and implement the abstract methods."""

    name: str = ""

    @property
    def version(self) -> str:
        """Changes whenever the same text would sound different, such as a new model file."""
        return self.name

    @abstractmethod
    def voices(self) -> list[Voice]:
        """Every voice the engine offers."""

    @abstractmethod
    def limits(self) -> Limits:
        """What the engine handles well."""

    @abstractmethod
    def speak(
        self, text: str, *, lang: str, voice: str, speed: float, lexicon: Lexicon | None
    ) -> Audio:
        """Speak one piece of text that fits within :meth:`limits`."""

    def knows_word(self, lang: str, word: str) -> bool | None:
        """Whether the voice has its own pronunciation for a word; ``None`` if it cannot tell."""
        return None

    def check_voice(self, lang: str, voice: str) -> str | None:
        """A problem with using ``voice`` for ``lang``, or ``None`` if it is fine."""
        by_id = {v.id: v for v in self.voices()}
        if voice not in by_id:
            same = sorted(v.id for v in by_id.values() if v.lang == lang)
            hint = f"; voices for {lang}: {', '.join(same)}" if same else ""
            return f"{self.name} has no voice {voice!r}{hint}"
        if by_id[voice].lang != lang.split("-")[0]:
            return f"voice {voice!r} speaks {by_id[voice].lang}, not {lang}"
        return None

    def say(
        self,
        text: str,
        *,
        lang: str,
        voice: str,
        speed: float = 1.0,
        lexicon: Lexicon | None = None,
    ) -> Audio:
        """Speak any length of text: split at sentence ends and join with a short pause."""
        limits = self.limits()
        pieces = split_sentences(text, limits.max_chars)
        if not pieces:
            raise EngineError("nothing to say: the text is empty")
        parts: list[Samples] = []
        gap = np.zeros(int(JOIN_PAUSE * limits.sample_rate), dtype=np.float32)
        for index, piece in enumerate(pieces):
            audio = self.speak(piece, lang=lang, voice=voice, speed=speed, lexicon=lexicon)
            if audio.sample_rate != limits.sample_rate:
                raise EngineError(
                    f"{self.name} returned {audio.sample_rate} Hz, expected {limits.sample_rate}"
                )
            if index:
                parts.append(gap)
            parts.append(audio.samples.astype(np.float32, copy=False))
        return Audio(np.concatenate(parts), limits.sample_rate)
