from __future__ import annotations

import math
import shutil
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from speakr2.config import Config, load_config
from tests.tables_data import complete_quiz_rows, write_quiz_xlsx

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def quiz_raw() -> dict[str, Any]:
    """The example config from SPEC.md as a plain dict, ready to be changed by a test."""
    data: dict[str, Any] = yaml.safe_load((FIXTURES / "quiz.yaml").read_text(encoding="utf-8"))
    return data


@pytest.fixture
def quiz_dir(tmp_path: Path) -> Path:
    """A folder holding the example config, the invented quiz and every file the config names.

    The quiz has every cell filled, so it validates with no errors. Sounds are empty stand-ins.
    """
    shutil.copy(FIXTURES / "quiz.yaml", tmp_path / "quiz.yaml")
    write_quiz_xlsx(tmp_path / "quiz.xlsx", complete_quiz_rows())
    (tmp_path / "lexicons").mkdir()
    (tmp_path / "lexicons" / "en.txt").write_text("", encoding="utf-8")
    write_tone(tmp_path / "sounds" / "ticks-3s.wav", 1000, 3.0, every=1.0)
    write_tone(tmp_path / "sounds" / "ticks-5s.wav", 1000, 5.0, rate=44100, every=1.0)
    write_tone(tmp_path / "sounds" / "ticks-8s.wav", 1200, 8.0, rate=48000, bits=24, channels=2,
               extensible=True, every=1.0)  # fmt: skip
    write_tone(tmp_path / "sounds" / "chime.wav", 660, 0.4)
    return tmp_path


def write_tone(
    path: Path,
    pitch: float,
    seconds: float,
    rate: int = 24000,
    bits: int = 16,
    channels: int = 1,
    extensible: bool = False,
    every: float | None = None,
) -> Path:
    """An invented sound effect as a PCM WAV file: a sine tone, or a short tick ``every`` seconds.

    ``extensible`` writes the longer header many editors use for 24-bit and stereo files.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    count = round(seconds * rate)
    peak = 0.25 * (2 ** (bits - 1))
    frames = bytearray()
    for i in range(count):
        t = i / rate
        audible = every is None or (t % every) < 0.04
        value = int(peak * math.sin(2 * math.pi * pitch * t)) if audible else 0
        sample = value.to_bytes(bits // 8, "little", signed=True)
        frames += sample * channels
    block = channels * bits // 8
    if extensible:
        guid = bytes.fromhex("0100000000001000800000aa00389b71")
        fmt = struct.pack("<HHIIHHHHI", 0xFFFE, channels, rate, rate * block, block, bits, 22,
                          bits, 3 if channels == 2 else 4) + guid  # fmt: skip
    else:
        fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * block, block, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(frames)) + bytes(frames)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path


@pytest.fixture
def write_config(tmp_path: Path) -> Callable[[dict[str, Any]], Path]:
    def write(data: dict[str, Any]) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    return write


Rows = list[list[Any]]


@pytest.fixture
def quiz(quiz_dir: Path) -> Callable[..., Config]:
    """The example quiz with the fake engine; call it again after changing cells or settings."""

    def make(
        change_rows: Callable[[Rows], None] | None = None,
        change_config: Callable[[dict[str, Any]], None] | None = None,
    ) -> Config:
        rows = complete_quiz_rows()
        if change_rows:
            change_rows(rows)
        write_quiz_xlsx(quiz_dir / "quiz.xlsx", rows)
        path = quiz_dir / "quiz.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for spec in data["languages"].values():
            spec["engine"] = "fake"
        if change_config:
            change_config(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
        return load_config(path)

    return make
