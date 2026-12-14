"""Turn the sheets a config names into rows per language, whatever the layout.

Every layout ends up the same: one :class:`Row` per item per language, whose
``values`` use plain column names. In a wide layout ``Question (hi)`` becomes
``Question`` in the Hindi row; shared columns such as ``ID`` and ``Topic`` appear
in every language's row.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from speakr2 import template
from speakr2.config import Config, TableSpec
from speakr2.readers import Cell, ReaderError, Sheet, read_sheets
from speakr2.scripts.detect import language_code

__all__ = ["Row", "Table", "cell_text", "load_tables", "split_language_column"]

_SUFFIX = re.compile(r"^(?P<base>.*?\S)\s*[\(\[]\s*(?P<label>[^()\[\]]+?)\s*[\)\]]\s*$")


def split_language_column(name: str, known: Iterable[str] = ()) -> tuple[str, str] | None:
    """``"Question (hi)"`` or ``"Question (Hindi)"`` as ``("Question", "hi")``; else ``None``."""
    match = _SUFFIX.match(name)
    if not match:
        return None
    code = language_code(match.group("label"), known)
    return (match.group("base"), code) if code else None


def cell_text(value: Cell) -> str | None:
    """A cell as text: whole-number floats lose their ``.0``, blank becomes ``None``."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


@dataclass(frozen=True)
class Row:
    table: str
    lang: str
    id: str
    values: Mapping[str, Cell]
    #: Where the row is, for messages: "Questions row 7".
    location: str
    #: Why a skip_when filter skips this row, or ``None``.
    skip_reason: str | None = None

    def text(self, column: str) -> str | None:
        return cell_text(self.values.get(column))


@dataclass
class Table:
    name: str
    spec: TableSpec
    #: Column names recipes can use, after language suffixes are removed.
    columns: list[str]
    rows: list[Row] = field(default_factory=list)
    #: Things a person should know that are not errors, such as unused language columns.
    notes: list[str] = field(default_factory=list)
    #: Wide layout only: per language, columns read from a plain shared column because
    #: that language has no column of its own, e.g. ``{"es": ["Fact"]}``.
    fallbacks: dict[str, list[str]] = field(default_factory=dict)

    def for_lang(self, lang: str) -> list[Row]:
        return [row for row in self.rows if row.lang == lang]


def load_tables(config: Config, langs: Iterable[str] | None = None) -> dict[str, Table]:
    """Read every table in the config for the given languages (all by default)."""
    wanted = list(langs) if langs is not None else list(config.languages)
    cache: dict[Path, dict[str, Sheet]] = {}
    tables = {}
    for name, spec in config.source.tables.items():
        path = config.resolve(spec.file or config.source.file)
        if path not in cache:
            cache[path] = read_sheets(path)
        sheets = cache[path]
        layout = config.source.layout
        if layout == "wide":
            table = _wide(name, spec, _pick_sheet(sheets, spec, path), wanted, config)
        elif layout == "long":
            table = _long(name, spec, _pick_sheet(sheets, spec, path), wanted, config)
        else:
            table = _tabs(name, spec, sheets, wanted, path)
        _apply_skips(table)
        tables[name] = table
    return tables


# ---------------------------------------------------------------- layouts


def _pick_sheet(sheets: dict[str, Sheet], spec: TableSpec, path: Path) -> Sheet:
    if spec.tab is not None:
        if spec.tab in sheets:
            return sheets[spec.tab]
        for title, sheet in sheets.items():
            if title.casefold() == spec.tab.casefold():
                return sheet
        raise ReaderError(f"{path}: no tab {spec.tab!r} (tabs: {', '.join(sheets)})")
    if len(sheets) == 1:
        return next(iter(sheets.values()))
    raise ReaderError(f"{path}: has several tabs ({', '.join(sheets)}); set 'tab' in the config")


def _require(sheet: Sheet, column: str, what: str) -> None:
    if column not in sheet.columns:
        raise ReaderError(
            f"{sheet.name}: no {what} column {column!r} (columns: {', '.join(sheet.columns)})"
        )


def _wide(name: str, spec: TableSpec, sheet: Sheet, langs: list[str], config: Config) -> Table:
    shared: list[str] = []
    per_lang: dict[str, dict[str, str]] = {lang: {} for lang in langs}
    bases: list[str] = []
    unused: Counter[str] = Counter()
    for column in sheet.columns:
        split = split_language_column(column, config.languages)
        if split is None:
            shared.append(column)
            continue
        base, code = split
        if code in per_lang:
            per_lang[code][base] = column
        elif code not in config.languages:
            unused[code] += 1
            continue
        if base not in bases:
            bases.append(base)
    columns = shared + [b for b in bases if b not in shared]
    table = Table(name, spec, columns, notes=list(sheet.notes))
    for code, count in sorted(unused.items()):
        table.notes.append(
            f"{count} column(s) for language {code!r}, which the config does not list"
        )
    if spec.id in bases and spec.id not in shared:
        raise ReaderError(
            f"{sheet.name}: the id column {spec.id!r} must be shared, not per language"
        )
    _require(sheet, spec.id, "id")
    for lang in langs:
        missing = [b for b in bases if b in shared and b not in per_lang[lang]]
        if missing:
            table.fallbacks[lang] = missing
    for index, raw in enumerate(sheet.rows):
        row_id = cell_text(raw[spec.id]) or ""
        for lang in langs:
            values: dict[str, Cell] = {col: raw[col] for col in shared}
            for base in bases:
                source = per_lang[lang].get(base)
                if source is not None:
                    values[base] = raw[source]
                else:
                    values.setdefault(base, None)
            table.rows.append(Row(name, lang, row_id, values, sheet.location(index)))
    return table


def _long(name: str, spec: TableSpec, sheet: Sheet, langs: list[str], config: Config) -> Table:
    lang_column = config.source.language_column
    _require(sheet, lang_column, "language")
    _require(sheet, spec.id, "id")
    columns = [c for c in sheet.columns if c != lang_column]
    table = Table(name, spec, columns, notes=list(sheet.notes))
    unknown: Counter[str] = Counter()
    unlisted: Counter[str] = Counter()
    for index, raw in enumerate(sheet.rows):
        label = cell_text(raw[lang_column]) or ""
        code = language_code(label, config.languages)
        if code is None:
            unknown[label or "(blank)"] += 1
            continue
        if code not in config.languages:
            unlisted[code] += 1
            continue
        if code not in langs:
            continue
        values = {col: raw[col] for col in columns}
        row_id = cell_text(raw[spec.id]) or ""
        table.rows.append(Row(name, code, row_id, values, sheet.location(index)))
    for label, count in sorted(unknown.items()):
        table.notes.append(f"{count} row(s) with language {label!r}, which is not a known language")
    for code, count in sorted(unlisted.items()):
        table.notes.append(f"{count} row(s) in language {code!r}, which the config does not list")
    return table


def _tabs(
    name: str, spec: TableSpec, sheets: dict[str, Sheet], langs: list[str], path: Path
) -> Table:
    pattern = spec.tab or "{lang}"
    found: dict[str, Sheet] = {}
    for lang in langs:
        wanted = template.render(pattern, {"lang": lang}).casefold()
        for title, sheet in sheets.items():
            if title.casefold() == wanted:
                found[lang] = sheet
                break
        else:
            if spec.tab is None:
                for title, sheet in sheets.items():
                    if language_code(title, [lang]) == lang:
                        found[lang] = sheet
                        break
    columns: list[str] = []
    for sheet in found.values():
        columns += [c for c in sheet.columns if c not in columns]
    table = Table(name, spec, columns)
    for lang in langs:
        if lang not in found:
            expected = template.render(pattern, {"lang": lang})
            table.notes.append(
                f"no tab {expected!r} for language {lang!r} in {path.name}; it has no rows"
            )
            continue
        sheet = found[lang]
        _require(sheet, spec.id, "id")
        table.notes.extend(sheet.notes)
        for index, raw in enumerate(sheet.rows):
            values = {col: raw.get(col) for col in columns}
            row_id = cell_text(raw[spec.id]) or ""
            table.rows.append(Row(name, lang, row_id, values, sheet.location(index)))
    return table


def _apply_skips(table: Table) -> None:
    if not table.spec.skip_when:
        return
    for column in table.spec.skip_when:
        if column not in table.columns:
            raise ReaderError(
                f"table {table.name}: skip_when names column {column!r}, which is not in the table"
            )
    rules = {
        column: {v.casefold() for v in ([wanted] if isinstance(wanted, str) else wanted)}
        for column, wanted in table.spec.skip_when.items()
    }
    rows = []
    for row in table.rows:
        reason = None
        for column, values in rules.items():
            text = row.text(column)
            if text is not None and text.casefold() in values:
                reason = f"{column} is {text!r}"
                break
        rows.append(row if reason is None else _with_reason(row, reason))
    table.rows = rows


def _with_reason(row: Row, reason: str) -> Row:
    return Row(row.table, row.lang, row.id, row.values, row.location, reason)
