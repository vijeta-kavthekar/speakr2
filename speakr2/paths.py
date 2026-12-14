"""Where a project's output goes, all under ``out/<project>/`` next to its config.

``out/`` is git-ignored: generated audio is never committed.
"""

from __future__ import annotations

from pathlib import Path

from speakr2.config import Config

__all__ = ["files_dir", "line_cache_dir", "preview_dir", "project_dir", "state_file"]


def project_dir(config: Config) -> Path:
    return config.resolve("out") / config.project


def files_dir(config: Config) -> Path:
    """Generated files, at the paths their recipes give: ``files/audio/hi/...``."""
    return project_dir(config) / "files"


def preview_dir(config: Config) -> Path:
    """Files made with ``generate --sample``; never uploaded."""
    return project_dir(config) / "preview"


def state_file(config: Config) -> Path:
    """The fingerprint of every generated file, to skip files whose inputs have not changed."""
    return project_dir(config) / "state.json"


def line_cache_dir(config: Config) -> Path:
    """Spoken lines, so a line used by several files is spoken once, even across runs."""
    return project_dir(config) / "cache" / "lines"
