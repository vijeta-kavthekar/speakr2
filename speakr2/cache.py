"""Where downloaded voice models live, and how they are fetched: once, then reused.

The cache sits outside any repository: ``SPEAKR2_CACHE`` if set, otherwise the
usual per-user cache folder (``%LOCALAPPDATA%\\speakr2\\cache`` on Windows,
``~/Library/Caches/speakr2`` on macOS, ``$XDG_CACHE_HOME/speakr2`` or
``~/.cache/speakr2`` elsewhere).
"""

from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

__all__ = ["CacheError", "Download", "cache_dir", "fetch"]


class CacheError(Exception):
    """A model file could not be downloaded or failed its checksum."""


@dataclass(frozen=True)
class Download:
    url: str
    #: File name inside the cache folder.
    name: str
    sha256: str
    size: int


def cache_dir() -> Path:
    override = os.environ.get("SPEAKR2_CACHE")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "speakr2" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "speakr2"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "speakr2"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(item: Download, folder: Path | None = None, quiet: bool = False) -> Path:
    """The cached file, downloading and checking it first if it is not there yet."""
    folder = folder or cache_dir()
    target = folder / item.name
    if target.is_file() and target.stat().st_size == item.size:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    if not quiet:
        print(
            f"Downloading {item.name} ({item.size / 1e6:.0f} MB) to {folder} (once only)",
            file=sys.stderr,
        )
    try:
        request = urllib.request.Request(item.url, headers={"User-Agent": "speakr2"})
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as out:
            done = 0
            next_report = 0.0
            while block := response.read(1 << 20):
                out.write(block)
                done += len(block)
                if not quiet and done / item.size >= next_report:
                    print(f"  {done / item.size:4.0%}", file=sys.stderr)
                    next_report += 0.25
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise CacheError(f"could not download {item.url}: {exc}") from None
    actual = _sha256(partial)
    if actual != item.sha256:
        partial.unlink(missing_ok=True)
        raise CacheError(
            f"{item.name} failed its checksum (expected {item.sha256[:12]}…, got {actual[:12]}…)"
        )
    partial.replace(target)
    return target
