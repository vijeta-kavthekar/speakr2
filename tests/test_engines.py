from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from speakr2.audio import encode, silence
from speakr2.cache import CacheError, Download, fetch
from speakr2.config import AudioSpec, load_config
from speakr2.engines import EngineError, get_engine
from speakr2.engines.base import JOIN_PAUSE, Audio, split_sentences
from speakr2.engines.fake import FakeEngine
from speakr2.engines.kokoro import KokoroEngine
from speakr2.lexicon import Lexicon
from speakr2.samples import SAMPLE_LINES
from speakr2.scripts.detect import dominant_script, expected_script

needs_ffmpeg = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)

# ---------------------------------------------------------------- splitting


def test_short_text_is_one_piece() -> None:
    assert split_sentences("  Hello   there. ", 50) == ["Hello there."]
    assert split_sentences("", 50) == []


def test_long_text_splits_at_sentence_ends() -> None:
    text = "One two three. Four five six! Seven eight nine? Ten."
    assert split_sentences(text, 30) == ["One two three. Four five six!", "Seven eight nine? Ten."]


def test_hindi_danda_ends_a_sentence() -> None:
    text = "बिल्ली दूध पीती है। हाथी पानी पीता है।"
    assert split_sentences(text, 20) == ["बिल्ली दूध पीती है।", "हाथी पानी पीता है।"]


def test_one_long_sentence_is_kept_whole() -> None:
    sentence = "word " * 30
    assert split_sentences(sentence, 20) == [sentence.strip()]


# ---------------------------------------------------------------- engines


def test_fake_engine_joins_long_text_with_a_pause() -> None:
    engine = FakeEngine()
    short = engine.say("Hello.", lang="en", voice="fake_en")
    assert short.sample_rate == 24000
    assert len(engine.calls) == 1

    text = "A" * 150 + ". " + "B" * 150 + "."
    long = engine.say(text, lang="en", voice="fake_en", speed=2.0)
    assert len(engine.calls) == 3
    pieces = 151 * 0.02 / 2.0 * 2
    assert long.seconds == pytest.approx(pieces + JOIN_PAUSE, abs=0.01)
    assert engine.calls[-1][3] == 2.0


def test_fake_engine_is_repeatable() -> None:
    first = FakeEngine().say("नमस्ते", lang="hi", voice="fake_hi")
    second = FakeEngine().say("नमस्ते", lang="hi", voice="fake_hi")
    assert np.array_equal(first.samples, second.samples)


def test_empty_text_is_refused() -> None:
    with pytest.raises(EngineError, match="empty"):
        FakeEngine().say("   ", lang="en", voice="fake_en")


def test_engine_registry() -> None:
    assert get_engine("fake") is get_engine("fake")
    with pytest.raises(EngineError, match="unknown engine 'polly'; use one of: kokoro, fake"):
        get_engine("polly")


def test_kokoro_voices() -> None:
    engine = KokoroEngine()
    voices = {v.id: v for v in engine.voices()}
    assert len(voices) == 54
    assert (voices["bf_emma"].lang, voices["bf_emma"].description) == ("en", "female, UK")
    assert voices["hf_alpha"].lang == "hi"
    assert voices["ef_dora"].lang == "es"
    assert voices["ff_siwis"].lang == "fr"
    assert engine.check_voice("en", "bf_emma") is None
    assert engine.check_voice("hi", "hm_psi") is None
    assert engine.check_voice("hi", "bf_emma") == "voice 'bf_emma' speaks en, not hi"
    problem = engine.check_voice("es", "ef_lola")
    assert problem == "kokoro has no voice 'ef_lola'; voices for es: ef_dora, em_alex, em_santa"


class StubTokenizer:
    def phonemize(self, text: str, lang: str = "en-us", norm: bool = True) -> str:
        return f"<{lang}:{text.strip()}>"


class StubKokoro:
    tokenizer = StubTokenizer()


def test_kokoro_word_list_pronunciations() -> None:
    kokoro = StubKokoro()
    line = "Our guide, Ngozi Okafor, reads. NGOZI waves."
    assert KokoroEngine._with_lexicon(kokoro, line, "en-gb", None) is None
    plain = Lexicon()
    plain.add("Okafor")  # listed, but no respelling: the voice reads it as written
    assert KokoroEngine._with_lexicon(kokoro, line, "en-gb", plain) is None

    lexicon = Lexicon()
    lexicon.add("Ngozi", "n-GOH-zee")
    lexicon.add("Okafor", "/ɔkˈafɔ/")
    assert KokoroEngine._with_lexicon(kokoro, line, "en-gb", lexicon) == (
        "<en-gb:Our guide,> <en-gb:ngohzee> ɔkˈafɔ <en-gb:, reads.> <en-gb:ngohzee> <en-gb:waves.>"
    )


def test_kokoro_refuses_wrong_voice_before_loading() -> None:
    with pytest.raises(EngineError, match="speaks en, not hi"):
        KokoroEngine().speak("नमस्ते", lang="hi", voice="bf_emma", speed=1.0, lexicon=None)


@pytest.mark.skipif(not os.environ.get("SPEAKR2_TEST_KOKORO"), reason="set SPEAKR2_TEST_KOKORO=1")
def test_kokoro_speaks_every_launch_language() -> None:  # pragma: no cover - needs the model
    engine = get_engine("kokoro")
    for lang, voice in (("en", "bf_emma"), ("hi", "hf_alpha"), ("es", "ef_dora")):
        audio = engine.say(SAMPLE_LINES[lang][2], lang=lang, voice=voice)
        assert 1.0 < audio.seconds < 10.0


# ---------------------------------------------------------------- sample lines


@pytest.mark.parametrize("lang", sorted(SAMPLE_LINES))
def test_sample_lines(lang: str) -> None:
    lines = SAMPLE_LINES[lang]
    assert len(lines) == 5
    assert dominant_script(lines) == expected_script(lang)
    assert not any(ch.isdigit() for line in lines for ch in line)
    assert "astronauts' footprints" in SAMPLE_LINES["en"][1]


# ---------------------------------------------------------------- cache


def make_download(tmp_path: Path, data: bytes, sha: str | None = None) -> Download:
    source = tmp_path / "source.bin"
    source.write_bytes(data)
    return Download(
        url=source.as_uri(),
        name="model.bin",
        sha256=sha or hashlib.sha256(data).hexdigest(),
        size=len(data),
    )


def test_fetch_downloads_once(tmp_path: Path) -> None:
    item = make_download(tmp_path, b"model bytes")
    cache = tmp_path / "cache"
    path = fetch(item, cache, quiet=True)
    assert path.read_bytes() == b"model bytes"
    (tmp_path / "source.bin").unlink()  # a second fetch must not download again
    assert fetch(item, cache, quiet=True) == path


def test_fetch_checks_the_checksum(tmp_path: Path) -> None:
    item = make_download(tmp_path, b"tampered", sha="0" * 64)
    cache = tmp_path / "cache"
    with pytest.raises(CacheError, match="failed its checksum"):
        fetch(item, cache, quiet=True)
    assert list(cache.iterdir()) == []


def test_fetch_reports_download_errors(tmp_path: Path) -> None:
    item = Download((tmp_path / "missing").as_uri(), "m.bin", "0" * 64, 1)
    with pytest.raises(CacheError, match="could not download"):
        fetch(item, tmp_path / "cache", quiet=True)


def test_cache_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from speakr2.cache import cache_dir

    monkeypatch.setenv("SPEAKR2_CACHE", str(tmp_path))
    assert cache_dir() == tmp_path


# ---------------------------------------------------------------- encoding


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["mp3", "wav", "ogg"])
def test_encode(tmp_path: Path, fmt: str) -> None:
    audio = FakeEngine().say("Hello there, this is a test line.", lang="en", voice="fake_en")
    spec = AudioSpec(format=fmt, bitrate="40k")  # type: ignore[arg-type]
    path = tmp_path / "out" / f"line.{fmt}"
    encode(audio, path, spec)
    assert path.stat().st_size > 1000


@needs_ffmpeg
def test_encode_silence(tmp_path: Path) -> None:
    encode(silence(0.5, 24000), tmp_path / "quiet.mp3", AudioSpec())
    assert (tmp_path / "quiet.mp3").exists()


def test_missing_ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from speakr2.audio import AudioError

    monkeypatch.delenv("SPEAKR2_FFMPEG", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(AudioError, match="ffmpeg was not found"):
        encode(Audio(np.zeros(10, dtype=np.float32), 24000), tmp_path / "x.mp3", AudioSpec())


# ---------------------------------------------------------------- voices command and validate


def fake_config(quiz_dir: Path) -> Path:
    path = quiz_dir / "quiz.yaml"
    text = path.read_text(encoding="utf-8").replace("engine: kokoro", "engine: fake")
    path.write_text(text, encoding="utf-8")
    return path


def test_voices_lists_kokoro(capsys: pytest.CaptureFixture[str]) -> None:
    from speakr2.cli import main

    assert main(["voices"]) == 0
    out = capsys.readouterr().out
    assert "Engine kokoro:" in out
    assert "hi: hf_alpha (female), hf_beta (female), hm_omega (male), hm_psi (male)" in out
    assert "fake" not in out


def test_voices_checks_config(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from speakr2.cli import main

    assert main(["voices", "-c", str(quiz_dir / "quiz.yaml")]) == 0
    assert "en: kokoro bf_emma at speed 0.92 (ok)" in capsys.readouterr().out


@needs_ffmpeg
def test_voices_sample(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from speakr2.cli import main

    config = fake_config(quiz_dir)
    out = quiz_dir / "samples"
    assert main(["voices", "-c", str(config), "--sample", "--out", str(out)]) == 0
    names = sorted(p.name for p in out.iterdir())
    assert len(names) == 15
    assert names[:2] == ["en-bf_emma-1.mp3", "en-bf_emma-2.mp3"]


def test_voices_sample_needs_config(capsys: pytest.CaptureFixture[str]) -> None:
    from speakr2.cli import main

    assert main(["voices", "--sample"]) == 2


def test_validate_checks_voices(quiz_dir: Path, quiz_raw: dict[str, Any]) -> None:
    from speakr2.validate import validate

    path = quiz_dir / "quiz.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("voice: hf_alpha", "voice: bf_emma"), encoding="utf-8")
    report = validate(load_config(path))
    assert [i.message for i in report.issues if i.check == "voice"] == [
        "languages.hi: voice 'bf_emma' speaks en, not hi"
    ]
    path.write_text(
        text.replace("engine: kokoro\n    voice: ef_dora", "engine: polly\n    voice: x")
    )
    report = validate(load_config(path))
    assert "unknown engine 'polly'" in next(i.message for i in report.issues if i.check == "voice")
