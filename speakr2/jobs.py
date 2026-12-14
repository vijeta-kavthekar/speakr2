"""Expand recipes over table rows: one job per row, language and variant value.

``validate`` uses this to check text and paths; ``generate`` will use it to build files.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from speakr2 import template
from speakr2.config import Config, RecipeSpec, RepeatStep, SayStep
from speakr2.tables import Row, Table, cell_text

__all__ = ["Job", "jobs_for", "matches", "path_columns", "say_columns", "values_for"]

Variant = tuple[str, int | float | str]


@dataclass(frozen=True)
class Job:
    recipe: str
    row: Row
    variant: Variant | None

    @property
    def lang(self) -> str:
        return self.row.lang

    def values(self) -> dict[str, object]:
        return values_for(self.row, self.variant)


def values_for(row: Row, variant: Variant | None) -> dict[str, object]:
    """Everything a template in a recipe can refer to for this row."""
    values: dict[str, object] = dict(row.values)
    values["lang"] = row.lang
    if variant is not None:
        values[variant[0]] = variant[1]
    return values


def _columns(templates: list[str], config: Config) -> list[str]:
    reserved = {"lang", *config.variants}
    found: list[str] = []
    for text in templates:
        for placeholder in template.placeholders(text):
            if placeholder.name not in reserved and placeholder.name not in found:
                found.append(placeholder.name)
    return found


def say_columns(config: Config, recipe: RecipeSpec) -> list[str]:
    """Table columns whose text a recipe speaks."""
    templates = [s.say for s in recipe.steps if isinstance(s, SayStep)]
    return _columns(templates, config)


def path_columns(config: Config, recipe: RecipeSpec) -> list[str]:
    """Table columns a recipe uses outside spoken text: in its path or repeat counts."""
    templates = [recipe.path] + [
        s.repeat.times
        for s in recipe.steps
        if isinstance(s, RepeatStep) and isinstance(s.repeat.times, str)
    ]
    return _columns(templates, config)


def jobs_for(config: Config, name: str, table: Table, langs: list[str]) -> Iterator[Job]:
    """Every file a recipe would make from a table, before checking any text."""
    recipe = config.recipes[name]
    variants: list[Variant | None] = [None]
    if recipe.for_each_variant is not None:
        key = recipe.for_each_variant
        variants = [(key, value) for value in config.variants[key]]
    for row in table.rows:
        if row.lang not in langs:
            continue
        for variant in variants:
            yield Job(name, row, variant)


def matches(row: Row, where: dict[str, str]) -> bool:
    """Whether a row has every ``--where`` value, ignoring case: ``Level=1`` matches 1.0."""
    for column, wanted in where.items():
        text = cell_text(row.values.get(column))
        if text is None or text.casefold() != wanted.casefold():
            return False
    return True
