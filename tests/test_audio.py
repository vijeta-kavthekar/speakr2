from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from speakr2 import paths
from speakr2.audio import find_ffmpeg
from speakr2.config import Config
from speakr2.generate import generate

pytestmark = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)

LUFS = re.compile(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")


def measure_loudness(path: Path) -> float:
    """Integrated loudness of a finished file, as ffmpeg's ebur128 filter reports it."""
    command = [
        find_ffmpeg(),
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-af",
        "ebur128",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, check=False)  # fmt: skip
    values = LUFS.findall(result.stderr.decode("utf-8", "replace"))
    assert values, f"ebur128 gave no loudness for {path}"
    return float(values[-1])


@pytest.mark.parametrize("target", [-16.0, -23.5])
def test_finished_file_lands_on_the_target_loudness(
    quiz: Callable[..., Config], target: float
) -> None:
    """The encoded file, not an earlier stage, must measure the configured loudness."""
    config = quiz(change_config=lambda data: data["audio"].update(loudness=target))
    generate(config, ["en"], sample=1)
    made = sorted(paths.preview_dir(config).rglob("*.mp3"))
    assert made, "generate made no sample file"

    measured = measure_loudness(made[0])
    assert abs(measured - target) <= 0.2, (
        f"{made[0].name} measures {measured:.2f} LUFS, target {target:.2f} LUFS"
    )
