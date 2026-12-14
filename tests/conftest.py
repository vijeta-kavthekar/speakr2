from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def quiz_raw() -> dict[str, Any]:
    """The example config from SPEC.md as a plain dict, ready to be changed by a test."""
    data: dict[str, Any] = yaml.safe_load((FIXTURES / "quiz.yaml").read_text(encoding="utf-8"))
    return data


@pytest.fixture
def quiz_dir(tmp_path: Path) -> Path:
    """A folder holding the example config and empty stand-ins for every file it names."""
    shutil.copy(FIXTURES / "quiz.yaml", tmp_path / "quiz.yaml")
    for rel in ("quiz.xlsx", "lexicons/en.txt", "sounds/tick.wav", "sounds/chime.wav"):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"")
    return tmp_path


@pytest.fixture
def write_config(tmp_path: Path) -> Callable[[dict[str, Any]], Path]:
    def write(data: dict[str, Any]) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    return write
