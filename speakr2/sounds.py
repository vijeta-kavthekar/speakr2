"""Sound effect files: WAV only, checked before use.

Accepted: uncompressed PCM, 16-bit or 24-bit, mono or stereo, at a common sample rate.
That covers what sound editors export by default. Anything else gets a clear message
saying what the file is and what to export instead. Loading converts a sound to the
project's sample rate and channels (see ``speakr2.audio.load_sound``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

__all__ = ["BITS", "CHANNELS", "RATES", "SoundError", "WavInfo", "read_wav_info"]

BITS = (16, 24)
CHANNELS = (1, 2)
RATES = (8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000)

_PCM = 1
_FLOAT = 3
_EXTENSIBLE = 0xFFFE
#: The sub-format GUID of PCM in an extensible header, after its first two bytes.
_PCM_GUID_TAIL = bytes.fromhex("000000001000800000aa00389b71")


class SoundError(Exception):
    """A sound file is missing, not a WAV file, or a kind of WAV Speakr2 does not read."""


@dataclass(frozen=True)
class WavInfo:
    bits: int
    channels: int
    sample_rate: int
    frames: int

    @property
    def seconds(self) -> float:
        return self.frames / self.sample_rate

    def describe(self) -> str:
        layout = {1: "mono", 2: "stereo"}.get(self.channels, f"{self.channels}-channel")
        return f"{self.bits}-bit {layout} at {self.sample_rate} Hz"


_EXPORT_HINT = "export it as 16-bit or 24-bit PCM WAV, mono or stereo"


def read_wav_info(path: Path) -> WavInfo:
    """Read a WAV file's format and check Speakr2 can use it."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SoundError(f"cannot read {path.name}: {exc.strerror or exc}") from None
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        kind = "an MP3 file" if data[:3] == b"ID3" or data[:2] == b"\xff\xfb" else "not WAV"
        raise SoundError(f"{path.name} is {kind}; {_EXPORT_HINT}")

    fmt: bytes | None = None
    data_size: int | None = None
    offset = 12
    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        size = struct.unpack_from("<I", data, offset + 4)[0]
        body = data[offset + 8 : offset + 8 + size]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            data_size = min(size, len(data) - offset - 8)
            break
        offset += 8 + size + (size & 1)
    if fmt is None or len(fmt) < 16 or data_size is None:
        raise SoundError(f"{path.name} is a damaged WAV file (no format or sound data)")

    code, channels, rate, _, block_align, bits = struct.unpack_from("<HHIIHH", fmt)
    if code == _EXTENSIBLE and len(fmt) >= 40:
        sub = fmt[24:40]
        code = _PCM if sub[2:] == _PCM_GUID_TAIL and sub[:2] == b"\x01\x00" else sub[0]
    if code == _FLOAT:
        raise SoundError(f"{path.name} is {bits}-bit floating-point WAV; {_EXPORT_HINT}")
    if code != _PCM:
        raise SoundError(f"{path.name} is compressed WAV (format {code}); {_EXPORT_HINT}")
    info = WavInfo(bits, channels, rate, data_size // block_align if block_align else 0)
    if bits not in BITS:
        raise SoundError(f"{path.name} is {info.describe()}; {_EXPORT_HINT}")
    if channels not in CHANNELS:
        raise SoundError(f"{path.name} has {channels} channels; {_EXPORT_HINT}")
    if rate not in RATES:
        common = ", ".join(str(r) for r in RATES)
        raise SoundError(f"{path.name} is at {rate} Hz; use a common rate: {common}")
    if info.frames == 0:
        raise SoundError(f"{path.name} has no sound in it")
    return info
