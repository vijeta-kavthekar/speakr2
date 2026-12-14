"""``speakr2 voices --sample``: the same 5 lines in every configured language."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from speakr2.audio import encode
from speakr2.config import Config
from speakr2.engines import EngineError, get_engine
from speakr2.lexicon import Lexicon, load_lexicon
from speakr2.samples import SAMPLE_LINES

__all__ = ["make_samples"]


def make_samples(config: Config, langs: Iterable[str], out: Path) -> list[Path]:
    """Speak the sample lines with each language's voice, speed and word list."""
    written: list[Path] = []
    for lang in langs:
        base = lang.split("-")[0]
        if base not in SAMPLE_LINES:
            raise EngineError(
                f"no sample lines for {lang!r} yet; add 5 lines to speakr2/samples.py"
            )
        spec = config.languages[lang]
        engine = get_engine(spec.engine)
        lexicon = load_lexicon(config.resolve(spec.lexicon)) if spec.lexicon else Lexicon()
        for number, line in enumerate(SAMPLE_LINES[base], start=1):
            audio = engine.say(line, lang=lang, voice=spec.voice, speed=spec.speed, lexicon=lexicon)
            path = out / f"{lang}-{spec.voice}-{number}.{config.audio.format}"
            encode(audio, path, config.audio)
            written.append(path)
    return written
