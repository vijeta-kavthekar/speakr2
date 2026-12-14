from __future__ import annotations

import math
import shutil
import struct
import wave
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
    write_tone(tmp_path / "sounds" / "tick.wav", 1000, 0.05)
    write_tone(tmp_path / "sounds" / "chime.wav", 660, 0.4)
    return tmp_path


def write_tone(path: Path, pitch: float, seconds: float, rate: int = 24000) -> Path:
    """A short invented sound effect: a sine tone as a 16-bit mono WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = int(seconds * rate)
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * pitch * i / rate)))
        for i in range(count)
    )
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(frames)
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
