from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import speakr2.engines as engines
from speakr2 import paths
from speakr2.audio import AudioError, load_sound
from speakr2.config import Config, ConfigError
from speakr2.generate import generate
from speakr2.sounds import SoundError, WavInfo, read_wav_info
from speakr2.validate import validate
from tests.conftest import write_tone

needs_ffmpeg = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)


@pytest.fixture(autouse=True)
def fresh_engines() -> Iterator[None]:
    engines._made.clear()
    yield
    engines._made.clear()


def question_steps(data: dict[str, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = data["recipes"]["question"]["steps"]
    return steps


# ---------------------------------------------------------------- 1. variant placeholders


def test_example_picks_ticks_by_thinking_time(quiz: Callable[..., Config]) -> None:
    config = quiz()
    assert config.recipes["question"].sound_names() == ["ticks-{think}s", "chime"]
    assert validate(config).ok


@pytest.mark.parametrize(
    ("sound", "message"),
    [
        ("ticks-{ID}", "sound 'ticks-{ID}' can only use the variant placeholder {think}"),
        ("ticks-{think", "ticks-{think"),
    ],
)
def test_sound_placeholders_in_config(
    quiz: Callable[..., Config], sound: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message.replace("{", r"\{").replace("}", r"\}")):
        quiz(change_config=lambda d: question_steps(d)[2].update(sound=sound))


def test_sound_placeholder_needs_a_variant(quiz: Callable[..., Config]) -> None:
    def change(data: dict[str, Any]) -> None:
        recipe = data["recipes"]["question"]
        del recipe["for_each_variant"]
        recipe["path"] = "audio/{lang}/{ID}.mp3"
        recipe["steps"] = [{"say": "{Question}"}, {"sound": "ticks-{think}s"}]

    with pytest.raises(ConfigError, match="and the recipe has no variant"):
        quiz(change_config=change)


def test_validate_names_the_missing_sound(quiz: Callable[..., Config]) -> None:
    config = quiz(change_config=lambda d: d["sounds"].pop("ticks-8s"))
    report = validate(config)
    assert [i.message for i in report.issues if i.check == "sound"] == [
        "recipes.question, think=8: no sound 'ticks-8s' in sounds (from 'ticks-{think}s')"
    ]
    assert not report.ok


def test_validate_names_a_missing_repeat_sound(quiz: Callable[..., Config]) -> None:
    def change(data: dict[str, Any]) -> None:
        data["sounds"] = {"tick-3": "sounds/ticks-3s.wav", "chime": "sounds/chime.wav"}
        question_steps(data)[2] = {"repeat": {"sound": "tick-{think}", "times": 2, "every": 1}}

    report = validate(quiz(change_config=change))
    assert [i.message for i in report.issues if i.check == "sound"] == [
        "recipes.question, think=5: no sound 'tick-5' in sounds (from 'tick-{think}')",
        "recipes.question, think=8: no sound 'tick-8' in sounds (from 'tick-{think}')",
    ]


@needs_ffmpeg
def test_each_thinking_time_gets_its_own_ticks(quiz: Callable[..., Config]) -> None:
    result = generate(quiz())
    length = {e.path: e.duration for e in result.entries}
    t3 = length["audio/hi/animals/l1/q-101-t3.mp3"]
    assert length["audio/hi/animals/l1/q-101-t5.mp3"] - t3 == pytest.approx(2.0, abs=0.01)
    assert length["audio/hi/animals/l1/q-101-t8.mp3"] - t3 == pytest.approx(5.0, abs=0.01)


@needs_ffmpeg
def test_changing_one_sound_remakes_only_its_files(
    quiz: Callable[..., Config], quiz_dir: Path
) -> None:
    generate(quiz())
    write_tone(quiz_dir / "sounds" / "ticks-5s.wav", 800, 5.0, every=0.5)
    result = generate(quiz())
    changed = {e.path for e in result.entries if e.status == "changed"}
    assert len(changed) == 12
    assert all(path.endswith("-t5.mp3") for path in changed)


@needs_ffmpeg
def test_repeat_with_a_placeholder(quiz: Callable[..., Config]) -> None:
    def change(data: dict[str, Any]) -> None:
        for think in (3, 5, 8):
            data["sounds"][f"tick-{think}"] = "sounds/chime.wav"
        question_steps(data)[2] = {
            "repeat": {"sound": "tick-{think}", "times": "{think}", "every": 1.0}
        }

    result = generate(quiz(change_config=change), ["en"])
    length = {e.path: e.duration for e in result.entries}
    t3 = length["audio/en/plants/l1/q-104-t3.mp3"]
    assert length["audio/en/plants/l1/q-104-t8.mp3"] - t3 == pytest.approx(5.0, abs=0.01)


# ---------------------------------------------------------------- 2. WAV input


@pytest.mark.parametrize(
    ("rate", "bits", "channels", "extensible"),
    [
        (24000, 16, 1, False),
        (44100, 16, 2, False),
        (48000, 24, 1, False),
        (96000, 24, 2, True),
        (22050, 16, 1, True),
        (8000, 16, 2, False),
    ],
)
def test_accepted_wav_files(
    tmp_path: Path, rate: int, bits: int, channels: int, extensible: bool
) -> None:
    path = write_tone(tmp_path / "s.wav", 440, 0.5, rate, bits, channels, extensible)
    assert read_wav_info(path) == WavInfo(bits, channels, rate, rate // 2)


def float_wav(path: Path) -> Path:
    write_tone(path, 440, 0.1, bits=32)
    data = bytearray(path.read_bytes())
    data[20:22] = (3).to_bytes(2, "little")  # format code 3: floating point
    path.write_bytes(bytes(data))
    return path


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda p: write_tone(p, 440, 0.1, bits=8), "s.wav is 8-bit mono at 24000 Hz; export"),
        (lambda p: write_tone(p, 440, 0.1, bits=32), "s.wav is 32-bit mono at 24000 Hz"),
        (float_wav, "s.wav is 32-bit floating-point WAV; export it as 16-bit or 24-bit PCM"),
        (lambda p: write_tone(p, 440, 0.1, channels=3), "s.wav has 3 channels"),
        (lambda p: write_tone(p, 440, 0.1, rate=12345), "s.wav is at 12345 Hz; use a common"),
        (lambda p: write_tone(p, 440, 0.0), "s.wav has no sound in it"),
        (lambda p: p.write_bytes(b"ID3\x04\x00" + bytes(100)), "s.wav is an MP3 file"),
        (lambda p: p.write_text("tick", encoding="utf-8"), "s.wav is not WAV"),
        (lambda p: p.write_bytes(b"RIFF\x04\x00\x00\x00WAVE"), "s.wav is a damaged WAV file"),
    ],
)
def test_refused_wav_files(tmp_path: Path, make: Callable[[Path], Any], message: str) -> None:
    path = tmp_path / "s.wav"
    make(path)
    with pytest.raises(SoundError, match=message):
        read_wav_info(path)


@needs_ffmpeg
@pytest.mark.parametrize("channels", [1, 2])
def test_load_converts_to_project_settings(tmp_path: Path, channels: int) -> None:
    path = write_tone(tmp_path / "s.wav", 440, 1.0, 48000, 24, 2, extensible=True)
    audio = load_sound(path, 24000, channels)
    assert audio.sample_rate == 24000
    assert audio.samples.shape == ((24000,) if channels == 1 else (24000, 2))
    assert float(np.max(np.abs(audio.samples))) == pytest.approx(0.25, abs=0.01)


@needs_ffmpeg
def test_load_refuses_a_bad_file_clearly(tmp_path: Path) -> None:
    path = write_tone(tmp_path / "s.wav", 440, 0.1, bits=8)
    with pytest.raises(AudioError, match=r"s\.wav is 8-bit mono at 24000 Hz; export it as"):
        load_sound(path, 24000)


def test_validate_reports_a_bad_sound_file(quiz: Callable[..., Config], quiz_dir: Path) -> None:
    config = quiz()
    write_tone(quiz_dir / "sounds" / "chime.wav", 660, 0.4, bits=8)
    report = validate(config)
    assert [i.message for i in report.issues if i.check == "sound"] == [
        "sounds.chime: chime.wav is 8-bit mono at 24000 Hz; "
        "export it as 16-bit or 24-bit PCM WAV, mono or stereo"
    ]


@needs_ffmpeg
def test_stereo_project(quiz: Callable[..., Config]) -> None:
    def change(data: dict[str, Any]) -> None:
        data["audio"].update(format="wav", channels=2, sample_rate=48000)
        data["recipes"]["question"]["path"] = "audio/{lang}/{ID}-t{think}.wav"

    config = quiz(change_config=change)
    result = generate(config, ["es"], {"ID": "q-101"})
    out = paths.files_dir(config) / "audio/es/q-101-t8.wav"
    info = read_wav_info(out)
    assert (info.channels, info.sample_rate, info.bits) == (2, 48000, 16)
    entry = next(e for e in result.entries if e.path == "audio/es/q-101-t8.wav")
    assert info.seconds == pytest.approx(entry.duration, abs=0.05)
