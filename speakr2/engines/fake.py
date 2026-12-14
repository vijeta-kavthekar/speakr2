"""A fake engine for tests: instant, needs no model, and always gives the same audio.

Each line becomes a quiet tone whose length grows with the text, so tests can
check timing, joining and encoding without a real voice.
"""

from __future__ import annotations

import hashlib

import numpy as np

from speakr2.engines.base import Audio, Engine, Limits, Voice
from speakr2.lexicon import Lexicon

SAMPLE_RATE = 24000
SECONDS_PER_CHAR = 0.02


class FakeEngine(Engine):
    name = "fake"

    def __init__(self) -> None:
        #: Every call to speak, for tests to inspect: (text, lang, voice, speed).
        self.calls: list[tuple[str, str, str, float]] = []

    def voices(self) -> list[Voice]:
        return [
            Voice(f"fake_{lang}", lang, f"test voice ({lang})")
            for lang in ("en", "hi", "es", "fr", "it", "pt", "ja", "zh")
        ]

    def check_voice(self, lang: str, voice: str) -> str | None:
        return None  # the fake engine speaks any language with any voice name

    def limits(self) -> Limits:
        return Limits(max_chars=200, sample_rate=SAMPLE_RATE)

    def speak(
        self, text: str, *, lang: str, voice: str, speed: float, lexicon: Lexicon | None
    ) -> Audio:
        self.calls.append((text, lang, voice, speed))
        seconds = max(0.1, len(text) * SECONDS_PER_CHAR / speed)
        digest = hashlib.sha256(f"{lang}|{voice}|{text}".encode()).digest()
        pitch = 200 + digest[0]  # 200-455 Hz, fixed for a given line
        t = np.arange(int(seconds * SAMPLE_RATE), dtype=np.float32) / SAMPLE_RATE
        samples = (0.1 * np.sin(2 * np.pi * pitch * t)).astype(np.float32)
        return Audio(samples, SAMPLE_RATE)
