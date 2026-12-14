"""Word lists: names and rare words a project tells the voice about, one file per language.

Format, UTF-8 text, one entry per line::

    # comments start with a hash
    Zanzibar                  # a word the voice should accept as it is
    Ngozi = en-GO-zee         # a word with a respelling to say instead

Words match regardless of case. An entry may hold several words ("New Delhi").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["Lexicon", "LexiconError", "load_lexicon"]


class LexiconError(Exception):
    """A word list could not be read."""


@dataclass
class Lexicon:
    #: Each entry as written, mapped to its respelling or ``None``.
    entries: dict[str, str | None] = field(default_factory=dict)
    #: Every single word that appears in an entry, case-folded.
    words: set[str] = field(default_factory=set)

    def __contains__(self, word: str) -> bool:
        return word.casefold() in self.words

    def add(self, entry: str, respelling: str | None = None) -> None:
        self.entries[entry] = respelling
        self.words.update(part.casefold() for part in entry.split())


def load_lexicon(path: Path) -> Lexicon:
    """Read a word list file."""
    lexicon = Lexicon()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise LexiconError(f"{path}: file not found") from None
    except UnicodeDecodeError:
        raise LexiconError(f"{path}: not UTF-8 text") from None
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        entry, sep, respelling = (part.strip() for part in line.partition("="))
        if not entry or (sep and not respelling):
            raise LexiconError(f"{path} line {number}: write 'word' or 'word = respelling'")
        lexicon.add(entry, respelling or None)
    return lexicon
