"""Cloud storage for generated files.

Speakr2 only ever lists and writes objects: it has no code that deletes from storage.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Storage", "StorageError", "Stored"]


class StorageError(Exception):
    """Storage is not set up, or refused a request. Messages never contain keys."""


@dataclass(frozen=True)
class Stored:
    """An object already in storage."""

    #: The MD5 of the content, as storage reports it for files uploaded in one piece.
    etag: str
    size: int


class Storage(ABC):
    @abstractmethod
    def list(self, prefix: str) -> dict[str, Stored]:
        """Every object whose key starts with ``prefix``."""

    @abstractmethod
    def put(
        self, key: str, path: Path, content_type: str, cache_control: str, fingerprint: str
    ) -> None:
        """Write the file at ``path`` to ``key``, replacing any object already there."""
