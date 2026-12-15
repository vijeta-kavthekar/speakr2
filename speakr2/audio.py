"""Encoding audio with ffmpeg: level to a target loudness, then write mp3, wav or ogg."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from speakr2.config import AudioSpec
from speakr2.engines.base import Audio
from speakr2.sounds import SoundError, read_wav_info

__all__ = ["AudioError", "encode", "find_ffmpeg", "load_sound", "resample", "silence"]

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


def _ffmpeg_samples(command: list[str], data: bytes | None, what: str) -> np.ndarray[Any, Any]:
    result = subprocess.run(command, input=data, capture_output=True, check=False)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"ffmpeg could not {what}: {message[-1] if message else 'error'}")
    return np.frombuffer(result.stdout, dtype="<f4").astype(np.float32)


def load_sound(path: Path, sample_rate: int, channels: int = 1) -> Audio:
    """Read a WAV sound effect, converted to ``sample_rate`` and ``channels``.

    The file is checked first (16-bit or 24-bit PCM, mono or stereo, common rate), so a
    wrong file gets a message saying how to export it, not an ffmpeg error.
    """
    try:
        info = read_wav_info(path)
    except SoundError as exc:
        raise AudioError(str(exc)) from None
    command = [find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if info.channels == 2 and channels == 1:
        # Average the two sides; ffmpeg's default mix is 3 dB louder than either side.
        command += ["-af", "pan=mono|c0=0.5*c0+0.5*c1"]
    command += ["-f", "f32le", "-ac", str(channels), "-ar", str(sample_rate), "pipe:1"]
    samples = _ffmpeg_samples(command, None, f"read {path}")
    if channels > 1:
        samples = samples.reshape(-1, channels)
    return Audio(samples, sample_rate)


def resample(audio: Audio, sample_rate: int) -> Audio:
    """Mono ``audio`` at another sample rate."""
    if audio.sample_rate == sample_rate:
        return audio
    command = [
        find_ffmpeg(), "-hide_banner", "-loglevel", "error",
        "-f", "f32le", "-ar", str(audio.sample_rate), "-ac", "1", "-i", "pipe:0",
        "-f", "f32le", "-ar", str(sample_rate), "-ac", "1", "pipe:1",
    ]  # fmt: skip
    data = np.ascontiguousarray(audio.samples, dtype="<f4").tobytes()
    return Audio(_ffmpeg_samples(command, data, "resample a line"), sample_rate)


def silence(seconds: float, sample_rate: int) -> Audio:
    return Audio(np.zeros(round(seconds * sample_rate), dtype=np.float32), sample_rate)


def _loudnorm(
    spec: AudioSpec,
    measured: dict[str, str] | None = None,
    target: float | None = None,
) -> str:
    """The loudnorm filter, with the first pass's measurements when they are known.

    A single pass both measures and levels, and lands about a decibel away from the target.
    The second pass uses the first pass's numbers and a linear gain, so the output is
    close to ``target`` (the configured loudness unless a correction is being applied).
    """
    loudness = spec.loudness if target is None else target
    options = f"I={loudness}:TP=-1.5:LRA=11"
    if measured:
        options += (
            f":measured_I={measured['input_i']}"
            f":measured_TP={measured['input_tp']}"
            f":measured_LRA={measured['input_lra']}"
            f":measured_thresh={measured['input_thresh']}"
            ":linear=true"
        )
    return f"loudnorm={options}"


def _input_args(audio: Audio) -> list[str]:
    channels = audio.samples.shape[1] if audio.samples.ndim == 2 else 1
    return [
        "-f",
        "f32le",
        "-ar",
        str(audio.sample_rate),
        "-ac",
        str(channels),
        "-i",
        "pipe:0",
    ]


def _measure_loudness(data: bytes, audio: Audio, spec: AudioSpec) -> dict[str, str] | None:
    """First pass: measure ``audio`` for loudnorm; None when it cannot be measured."""
    command = [
        find_ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "info",
        *_input_args(audio),
        "-af",
        _loudnorm(spec) + ":print_format=json",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, input=data, capture_output=True, check=False)
    if result.returncode != 0:
        return None
    text = result.stderr.decode("utf-8", "replace")
    start, end = text.rfind("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        values = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    keys = ("input_i", "input_tp", "input_lra", "input_thresh")
    if not all(str(values.get(key, "")) not in ("", "-inf", "inf", "nan") for key in keys):
        return None
    return {key: str(values[key]) for key in keys}


def _measure_file(path: Path) -> float | None:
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
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        return None
    text = result.stderr.decode("utf-8", "replace")
    values = re.findall(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS", text)
    return float(values[-1]) if values else None


def _write_audio(data: bytes, audio: Audio, path: Path, spec: AudioSpec, filters: str) -> None:
    command = [
        find_ffmpeg(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *_input_args(audio),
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
    result = subprocess.run(command, input=data, capture_output=True, check=False)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"ffmpeg could not write {path}: {message[-1] if message else 'error'}")


def encode(audio: Audio, path: Path, spec: AudioSpec) -> None:
    """Level ``audio`` to ``spec.loudness`` and write it to ``path`` in ``spec.format``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.ascontiguousarray(audio.samples, dtype="<f4").tobytes()
    resample = f"aresample={spec.sample_rate}"
    if not (audio.samples.size and float(np.max(np.abs(audio.samples))) > 1e-4):
        # Silence has no loudness to level; levelling it would make invalid samples.
        _write_audio(data, audio, path, spec, resample)
        return

    measured = _measure_loudness(data, audio, spec)
    _write_audio(data, audio, path, spec, _loudnorm(spec, measured) + "," + resample)
    # Encoding can shift the measured loudness a little (MP3 adds frames at the start and
    # end, which moves ebur128's gating blocks). Measure the finished file and correct the
    # target by the difference, so the file that ships measures the configured loudness.
    finished = _measure_file(path)
    if finished is None:
        return
    correction = spec.loudness - finished
    if abs(correction) > 0.1:
        filters = _loudnorm(spec, measured, target=spec.loudness + correction) + "," + resample
        _write_audio(data, audio, path, spec, filters)
