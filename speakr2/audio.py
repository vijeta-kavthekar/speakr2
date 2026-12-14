"""Encoding audio with ffmpeg: level to a target loudness, then write mp3, wav or ogg."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from speakr2.config import AudioSpec
from speakr2.engines.base import Audio

__all__ = ["AudioError", "encode", "find_ffmpeg", "load_sound", "silence"]

_CODECS = {
    "mp3": ["-c:a", "libmp3lame"],
    "ogg": ["-c:a", "libvorbis"],
    "wav": ["-c:a", "pcm_s16le"],
}


class AudioError(Exception):
    """ffmpeg is missing or could not encode a file."""


def find_ffmpeg() -> str:
    """The ffmpeg program: ``SPEAKR2_FFMPEG`` if set, otherwise ``ffmpeg`` on the PATH."""
    found = os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")
    if not found:
        raise AudioError(
            "ffmpeg was not found. Install it (https://ffmpeg.org/download.html) and make sure "
            "it is on the PATH, or set SPEAKR2_FFMPEG to its full path."
        )
    return found


def load_sound(path: Path, sample_rate: int) -> Audio:
    """Decode any sound file ffmpeg can read into mono samples at ``sample_rate``."""
    command = [
        find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(path),
        "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "pipe:1",
    ]  # fmt: skip
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"ffmpeg could not read {path}: {message[-1] if message else 'error'}")
    return Audio(np.frombuffer(result.stdout, dtype="<f4").astype(np.float32), sample_rate)


def silence(seconds: float, sample_rate: int) -> Audio:
    return Audio(np.zeros(round(seconds * sample_rate), dtype=np.float32), sample_rate)


def encode(audio: Audio, path: Path, spec: AudioSpec) -> None:
    """Level ``audio`` to ``spec.loudness`` and write it to ``path`` in ``spec.format``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    filters = f"aresample={spec.sample_rate}"
    if audio.samples.size and float(np.max(np.abs(audio.samples))) > 1e-4:
        # Silence has no loudness to level; levelling it would make invalid samples.
        filters = f"loudnorm=I={spec.loudness}:TP=-1.5:LRA=11," + filters
    command = [
        find_ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "f32le",
        "-ar",
        str(audio.sample_rate),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-af",
        filters,
        "-ac",
        str(spec.channels),
        "-ar",
        str(spec.sample_rate),
        *_CODECS[spec.format],
    ]
    if spec.format != "wav":
        command += ["-b:a", spec.bitrate]
    command += ["-map_metadata", "-1", str(path)]
    data = np.ascontiguousarray(audio.samples, dtype="<f4").tobytes()
    result = subprocess.run(command, input=data, capture_output=True, check=False)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"ffmpeg could not write {path}: {message[-1] if message else 'error'}")
