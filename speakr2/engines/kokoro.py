"""The ``kokoro`` engine: the Kokoro-82M v1.0 voice model, run on the CPU.

Kokoro runs through kokoro-onnx (onnxruntime). Text becomes phonemes with
espeak-ng, which kokoro-onnx installs as a separate package. The model files are
downloaded once into the cache (see :mod:`speakr2.cache`) and checked against
pinned checksums.

Configs only ever say ``engine: kokoro``; the runtime underneath can change
without touching them.

Word lists: an entry with a respelling replaces how that word is said. Write the
respelling as plain letters (``Ngozi = n-goh-zee``), which espeak-ng reads by the
spelling rules of the line's language, or as phonemes between slashes
(``Ngozi = /ŋɡˈəʊzi/``) for exact control. Plain respellings are read as one
lower-case word: capitals and hyphens only help the person writing them.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np

from speakr2.cache import Download, fetch
from speakr2.engines.base import Audio, Engine, EngineError, Limits, Voice
from speakr2.lexicon import Lexicon

__all__ = ["MODEL", "VOICES", "KokoroEngine"]

_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
MODEL = Download(
    url=f"{_RELEASE}/kokoro-v1.0.onnx",
    name="kokoro-v1.0.onnx",
    sha256="7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    size=325532387,
)
VOICES = Download(
    url=f"{_RELEASE}/voices-v1.0.bin",
    name="voices-v1.0.bin",
    sha256="bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    size=28214398,
)
SAMPLE_RATE = 24000

#: Voice-name prefix letter: (language in configs, espeak-ng language).
_PREFIX = {
    "a": ("en", "en-us"),
    "b": ("en", "en-gb"),
    "e": ("es", "es"),
    "f": ("fr", "fr-fr"),
    "h": ("hi", "hi"),
    "i": ("it", "it"),
    "j": ("ja", "ja"),
    "p": ("pt", "pt-br"),
    "z": ("zh", "cmn"),
}

#: The voices in voices-v1.0.bin.
_VOICE_IDS = [
    "af_alloy",
    "af_aoede",
    "af_bella",
    "af_heart",
    "af_jessica",
    "af_kore",
    "af_nicole",
    "af_nova",
    "af_river",
    "af_sarah",
    "af_sky",
    "am_adam",
    "am_echo",
    "am_eric",
    "am_fenrir",
    "am_liam",
    "am_michael",
    "am_onyx",
    "am_puck",
    "am_santa",
    "bf_alice",
    "bf_emma",
    "bf_isabella",
    "bf_lily",
    "bm_daniel",
    "bm_fable",
    "bm_george",
    "bm_lewis",
    "ef_dora",
    "em_alex",
    "em_santa",
    "ff_siwis",
    "hf_alpha",
    "hf_beta",
    "hm_omega",
    "hm_psi",
    "if_sara",
    "im_nicola",
    "jf_alpha",
    "jf_gongitsune",
    "jf_nezumi",
    "jf_tebukuro",
    "jm_kumo",
    "pf_dora",
    "pm_alex",
    "pm_santa",
    "zf_xiaobei",
    "zf_xiaoni",
    "zf_xiaoxiao",
    "zf_xiaoyi",
    "zm_yunjian",
    "zm_yunxi",
    "zm_yunxia",
    "zm_yunyang",
]

_ACCENT = {"a": "US", "b": "UK"}


def _describe(voice_id: str) -> str:
    gender = {"f": "female", "m": "male"}.get(voice_id[1], "")
    accent = _ACCENT.get(voice_id[0])
    return f"{gender}, {accent}" if accent else gender


class KokoroEngine(Engine):
    name = "kokoro"

    def __init__(self) -> None:
        self._model: Any = None

    @property
    def version(self) -> str:
        return f"kokoro:{MODEL.sha256[:12]}:{VOICES.sha256[:12]}"

    def voices(self) -> list[Voice]:
        return [Voice(v, _PREFIX[v[0]][0], _describe(v)) for v in _VOICE_IDS]

    def limits(self) -> Limits:
        # Kokoro takes up to 510 phonemes at once; about 250 characters stays well inside it.
        return Limits(max_chars=250, sample_rate=SAMPLE_RATE)

    def _load(self) -> Any:
        if self._model is None:
            try:
                from kokoro_onnx import Kokoro
            except ImportError as exc:  # pragma: no cover - a broken install
                raise EngineError(f"kokoro-onnx is not installed: {exc}") from None
            model = fetch(MODEL)
            voices = fetch(VOICES)
            self._model = Kokoro(str(model), str(voices))
        return self._model

    def speak(
        self, text: str, *, lang: str, voice: str, speed: float, lexicon: Lexicon | None
    ) -> Audio:
        problem = self.check_voice(lang, voice)
        if problem:
            raise EngineError(problem)
        espeak_lang = _PREFIX[voice[0]][1]
        kokoro = self._load()
        phonemes = self._with_lexicon(kokoro, text, espeak_lang, lexicon)
        try:
            if phonemes is None:
                samples, rate = kokoro.create(text, voice=voice, speed=speed, lang=espeak_lang)
            else:
                samples, rate = kokoro.create(phonemes, voice=voice, speed=speed, is_phonemes=True)
        except Exception as exc:
            raise EngineError(f"kokoro could not speak {text[:40]!r}: {exc}") from exc
        return Audio(np.asarray(samples, dtype=np.float32), int(rate))

    @staticmethod
    def _with_lexicon(
        kokoro: Any, text: str, espeak_lang: str, lexicon: Lexicon | None
    ) -> str | None:
        """Phonemes for the text with word-list respellings applied, or ``None`` if none apply."""
        if lexicon is None:
            return None
        respelled = {k.casefold(): v for k, v in lexicon.entries.items() if v}
        if not respelled:
            return None
        words = sorted(respelled, key=len, reverse=True)
        pattern = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I)
        parts = pattern.split(text)
        if len(parts) == 1:
            return None
        phonemes: list[str] = []
        for index, part in enumerate(parts):
            if index % 2:
                spelling = respelled[part.casefold()]
                if len(spelling) > 2 and spelling.startswith("/") and spelling.endswith("/"):
                    phonemes.append(spelling[1:-1].strip())
                else:
                    # espeak-ng spells out capitals ("GOH" as G-O-H), so read the
                    # respelling as one lower-case word: "n-GOH-zee" becomes "ngohzee".
                    plain = spelling.lower().replace("-", "")
                    phonemes.append(kokoro.tokenizer.phonemize(plain, espeak_lang))
            elif part.strip():
                phonemes.append(kokoro.tokenizer.phonemize(part, espeak_lang))
        return " ".join(p for p in phonemes if p)
