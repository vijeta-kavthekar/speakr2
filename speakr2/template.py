"""Placeholder templates such as ``audio/{lang}/{Topic|slug}/{ID}.mp3``.

A placeholder is ``{name}`` or ``{name|filter}``. ``name`` is a column name, the
reserved name ``lang`` or the name of a variant. Literal braces are written ``{{``
and ``}}``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass

__all__ = ["FILTERS", "Placeholder", "TemplateError", "parse", "placeholders", "render", "slug"]


class TemplateError(ValueError):
    """A template is malformed or refers to a value that is not available."""


def slug(value: str) -> str:
    """Lower-case ASCII slug: ``"Big Cats & Dogs"`` becomes ``"big-cats-dogs"``."""
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    result = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if not result:
        raise TemplateError(f"cannot make a file-safe name from {value!r}")
    return result


FILTERS: dict[str, Callable[[str], str]] = {
    "slug": slug,
    "lower": str.lower,
    "upper": str.upper,
}


@dataclass(frozen=True)
class Placeholder:
    name: str
    filter: str | None = None


_TOKEN = re.compile(r"\{\{|\}\}|\{([^{}]*)\}|[{}]")


def parse(template: str) -> list[str | Placeholder]:
    """Split a template into literal text and placeholders, checking its syntax."""
    parts: list[str | Placeholder] = []
    literal: list[str] = []
    pos = 0
    for match in _TOKEN.finditer(template):
        literal.append(template[pos : match.start()])
        pos = match.end()
        token = match.group(0)
        if token == "{{":
            literal.append("{")
        elif token == "}}":
            literal.append("}")
        elif token in ("{", "}"):
            raise TemplateError(f"unmatched {token!r} in template {template!r}")
        else:
            body = match.group(1)
            name, sep, filter_name = body.partition("|")
            name = name.strip()
            filter_name = filter_name.strip()
            if not name:
                raise TemplateError(f"empty placeholder in template {template!r}")
            if sep and filter_name not in FILTERS:
                known = ", ".join(sorted(FILTERS))
                raise TemplateError(
                    f"unknown filter {filter_name!r} in template {template!r} (known: {known})"
                )
            text = "".join(literal)
            if text:
                parts.append(text)
            literal = []
            parts.append(Placeholder(name, filter_name or None))
    literal.append(template[pos:])
    tail = "".join(literal)
    if tail:
        parts.append(tail)
    return parts


def placeholders(template: str) -> list[Placeholder]:
    """All placeholders in a template, in order."""
    return [part for part in parse(template) if isinstance(part, Placeholder)]


def render(template: str, values: Mapping[str, object]) -> str:
    """Fill a template from ``values``; a missing value is an error."""
    out = []
    for part in parse(template):
        if isinstance(part, str):
            out.append(part)
            continue
        if part.name not in values:
            raise TemplateError(f"no value for {{{part.name}}} in template {template!r}")
        value = values[part.name]
        text = _format_value(value)
        if part.filter:
            text = FILTERS[part.filter](text)
        out.append(text)
    return "".join(out)


def _format_value(value: object) -> str:
    # Spreadsheets often hand back whole numbers as floats: show 1.0 as "1".
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
