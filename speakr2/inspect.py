"""``speakr2 inspect``: describe a spreadsheet it has never seen and draft a config.

It lists every sheet and column with sample values, works out the language
layout and which languages are present, guesses the id column, the text worth
speaking and the columns to group by, and writes a draft config with every
guess marked ``CONFIRM``. It never generates audio.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from speakr2.readers import Cell, Sheet, read_sheets
from speakr2.scripts.detect import (
    LANGUAGES,
    dominant_script,
    expected_script,
    guess_language,
    language_code,
)
from speakr2.tables import cell_text, split_language_column

__all__ = ["DEFAULT_VOICES", "Inspection", "TableGuess", "draft_config", "inspect_file", "report"]

Layout = Literal["wide", "long", "tabs"]

#: Kokoro voices used in drafts. A fluent speaker should approve each one.
DEFAULT_VOICES: dict[str, str] = {
    "en": "bf_emma",
    "hi": "hf_alpha",
    "es": "ef_dora",
    "fr": "ff_siwis",
    "it": "if_sara",
    "pt": "pf_dora",
    "ja": "jf_alpha",
    "zh": "zf_xiaobei",
}

_ID_NAMES = {"id", "key", "code", "ref", "itemid", "rowid", "uid", "slug"}
_STATUS_NAMES = {"status", "state", "review", "reviewstatus", "approved", "ready", "stage"}
_SKIP_VALUES = {
    "needs change", "needs changes", "todo", "to do", "draft", "skip", "no", "rejected",
    "pending", "hold", "on hold", "needs review", "wip", "fix", "remove",
}  # fmt: skip
_NOT_SPOKEN = re.compile(r"note|comment|remark|translator|source|url|link|image|audio|file", re.I)
_LANG_COLUMN_NAMES = {"language", "lang", "locale", "idioma", "langue", "bhasha", "भाषा"}


@dataclass
class ColumnInfo:
    name: str
    kind: str
    samples: list[str]
    filled: int
    distinct: int
    avg_length: float
    script: str | None
    #: Language and plain name when the column name carries a language, e.g. "Question (hi)".
    lang: str | None = None
    base: str = ""
    role: str = ""

    @property
    def key(self) -> str:
        return self.base or self.name


@dataclass
class SheetInfo:
    name: str
    rows: int
    columns: list[ColumnInfo]
    notes: list[str]


@dataclass
class TableGuess:
    name: str
    sheet: str
    #: Tab setting for the config, or ``None`` for CSV and JSON.
    tab: str | None
    id_column: str | None
    speak: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    status: tuple[str, list[str]] | None = None


@dataclass
class Inspection:
    path: Path
    sheets: list[SheetInfo]
    layout: Layout
    layout_reason: str
    languages: dict[str, str]
    language_column: str | None
    tables: list[TableGuess]
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- describing columns


def _kind(values: list[Cell]) -> str:
    present = [v for v in values if v is not None]
    if not present:
        return "empty"
    kinds = set()
    for v in present:
        if isinstance(v, bool):
            kinds.add("yes/no")
        elif isinstance(v, int) or (isinstance(v, float) and v.is_integer()):
            kinds.add("integer")
        elif isinstance(v, float):
            kinds.add("number")
        elif isinstance(v, (dt.date, dt.datetime, dt.time)):
            kinds.add("date")
        elif isinstance(v, str) and re.fullmatch(r"-?\d+", v):
            kinds.add("integer")
        elif isinstance(v, str) and re.fullmatch(r"-?\d+[.,]\d+", v):
            kinds.add("number")
        else:
            kinds.add("text")
    if kinds == {"integer", "number"}:
        return "number"
    return kinds.pop() if len(kinds) == 1 else "mixed"


def _describe(sheet: Sheet, known: list[str]) -> SheetInfo:
    columns = []
    for name in sheet.columns:
        values = [row.get(name) for row in sheet.rows]
        texts = [t for t in (cell_text(v) for v in values) if t is not None]
        samples = list(dict.fromkeys(texts))[:3]
        info = ColumnInfo(
            name=name,
            kind=_kind(values),
            samples=samples,
            filled=len(texts),
            distinct=len(set(texts)),
            avg_length=sum(map(len, texts)) / len(texts) if texts else 0.0,
            script=dominant_script(texts),
        )
        split = split_language_column(name, known)
        if split is not None:
            info.base, info.lang = split
        columns.append(info)
    return SheetInfo(sheet.name, len(sheet.rows), columns, list(sheet.notes))


def _norm(name: str) -> str:
    """Column name with case, spaces and punctuation removed: "Item ID" -> "itemid"."""
    return re.sub(r"[\W_]+", "", name.casefold())


# ---------------------------------------------------------------- guessing


def inspect_file(path: str | Path) -> Inspection:
    """Read a spreadsheet and guess how to turn it into audio."""
    path = Path(path)
    sheets = read_sheets(path)
    infos = {name: _describe(sheet, []) for name, sheet in sheets.items()}
    usable = {n: s for n, s in sheets.items() if s.rows}
    notes: list[str] = [f"{n}: {note}" for n, i in infos.items() for note in i.notes]
    if not usable:
        notes.append("no sheet has any rows")

    is_excel = path.suffix.lower() in (".xlsx", ".xlsm")

    # 1. A tab per language?
    tab_langs = {name: language_code(name) for name in usable}
    lang_tabs = {code: name for name, code in tab_langs.items() if code}
    if len(lang_tabs) >= 2:
        languages = {code: "tab names" for code in lang_tabs}
        first = infos[next(iter(lang_tabs.values()))]
        guess = _guess_table(
            _table_name(path.stem), first, sheet=first.name, tab=None, sheet_rows=usable[first.name]
        )
        others = [n for n in usable if not tab_langs[n]]
        if others:
            notes.append(f"tabs not named after a language are left out: {', '.join(others)}")
        _check_scripts_by_sheet({c: infos[n] for c, n in lang_tabs.items()}, guess, notes)
        return Inspection(
            path, list(infos.values()), "tabs", "tabs are named after languages",
            languages, None, [guess], notes,
        )  # fmt: skip

    # 2. One row per item per language?
    for name, info in infos.items():
        if name not in usable:
            continue
        lang_col = _find_language_column(info, sheets[name])
        if lang_col is None:
            continue
        sheet = sheets[name]
        found: Counter[str] = Counter()
        for row in sheet.rows:
            code = language_code(cell_text(row.get(lang_col)) or "")
            if code:
                found[code] += 1
        languages = {code: f"{lang_col!r} column" for code, _ in found.most_common()}
        guess = _guess_table(
            _table_name(name if is_excel else path.stem), info, sheet=name,
            tab=name if is_excel else None, language_column=lang_col, sheet_rows=sheet,
        )  # fmt: skip
        _check_scripts_long(sheet, lang_col, guess, notes)
        reason = f"the {lang_col!r} column gives each row's language"
        return Inspection(
            path, list(infos.values()), "long", reason, languages, lang_col, [guess], notes
        )

    # 3. Language in the column names, or a single language.
    languages = {}
    tables = []
    for name, info in infos.items():
        if name not in usable:
            continue
        for col in info.columns:
            if col.lang and col.lang not in languages:
                languages[col.lang] = "column names"
        guess = _guess_table(
            _table_name(name if is_excel else path.stem), info, sheet=name,
            tab=name if is_excel else None, sheet_rows=sheets[name],
        )  # fmt: skip
        if guess.speak:
            tables.append(guess)
    if languages:
        for info in infos.values():
            _check_scripts_wide(info, notes)
        reason = "column names end in a language, such as 'Question (hi)'"
    else:
        texts = [
            s for info in infos.values() for c in info.columns
            if c.role == "speak" for s in c.samples
        ]  # fmt: skip
        code, confidence = guess_language(texts)
        code = code or "en"
        languages = {code: f"script of the text ({confidence:.0%} sure)"}
        reason = "one language only; no language found in tab or column names"
        label = LANGUAGES[code].name if code in LANGUAGES else code
        notes.append(f"only one language found; guessed {label}")
    return Inspection(path, list(infos.values()), "wide", reason, languages, None, tables, notes)


def _find_language_column(info: SheetInfo, sheet: Sheet) -> str | None:
    for col in info.columns:
        if col.lang or col.filled == 0 or col.distinct > 20:
            continue
        values = [cell_text(row.get(col.name)) for row in sheet.rows]
        present = [v for v in values if v]
        matched = sum(1 for v in present if language_code(v))
        named = _norm(col.name) in {_norm(n) for n in _LANG_COLUMN_NAMES}
        # A named column may hold a few odd values; an unnamed one must look like languages.
        enough = present and matched / len(present) >= (0.6 if named else 0.9)
        if enough and (named or col.distinct >= 2):
            return col.name
    return None


def _guess_table(
    name: str,
    info: SheetInfo,
    *,
    sheet: str,
    tab: str | None,
    language_column: str | None = None,
    sheet_rows: Sheet | None = None,
) -> TableGuess:
    guess = TableGuess(name=name, sheet=sheet, tab=tab, id_column=None)
    rows = max(info.rows, 1)
    lang_count = 1
    if language_column and sheet_rows is not None:
        langs = {cell_text(r.get(language_column)) for r in sheet_rows.rows}
        lang_count = max(len(langs - {None}), 1)
    items = rows / lang_count

    # Id column: a familiar name first, else the first column that is filled and unique.
    def unique(col: ColumnInfo) -> bool:
        return col.filled == info.rows and col.distinct >= items and col.lang is None

    candidates = [c for c in info.columns if c.name != language_column and c.lang is None]
    by_name = [c for c in candidates if _norm(c.name) in _ID_NAMES or _norm(c.name).endswith("id")]
    for col in by_name + candidates:
        if unique(col) and col.kind in ("text", "integer", "mixed"):
            guess.id_column = col.name
            col.role = "id"
            break

    seen_bases: set[str] = set()
    for col in info.columns:
        if col.role == "id" or col.name == language_column:
            if col.name == language_column:
                col.role = "language"
            continue
        if col.kind == "empty":
            col.role = "empty"
            continue
        norm = _norm(col.key)
        if norm in _STATUS_NAMES:
            col.role = "status"
            skip = [s for s in col.samples if s.casefold() in _SKIP_VALUES]
            values = sorted({cell_text(v) or "" for v in _values(sheet_rows, col.name)} - {""})
            skip = [v for v in values if v.casefold() in _SKIP_VALUES] or skip
            if guess.status is None:
                guess.status = (col.key, skip)
            continue
        if _NOT_SPOKEN.search(col.key):
            col.role = "ignored"
            continue
        low_cardinality = col.distinct <= max(2, items * 0.5) and col.distinct < col.filled
        if (
            col.lang is None
            and low_cardinality
            and (
                (col.kind == "text" and col.avg_length <= 25)
                or (col.kind == "integer" and col.distinct <= 20)
            )
        ):
            col.role = "group"
            guess.groups.append(col.name)
            continue
        if col.kind in ("text", "mixed") and col.avg_length >= 1:
            col.role = "speak"
            if col.key not in seen_bases:
                seen_bases.add(col.key)
                guess.speak.append(col.key)
            continue
        col.role = "ignored"
    return guess


def _values(sheet: Sheet | None, column: str) -> list[Cell]:
    return [row.get(column) for row in sheet.rows] if sheet is not None else []


def _table_name(label: str) -> str:
    ident = re.sub(r"[^A-Za-z0-9_]+", "_", label).strip("_").lower()
    if not ident or not ident[0].isalpha():
        ident = f"t_{ident}" if ident else "items"
    return ident


# ---------------------------------------------------------------- script checks


def _script_note(where: str, code: str, script: str | None) -> str | None:
    expected = expected_script(code)
    if script and expected and script != expected:
        return f"CONFIRM: {where} is meant to be {code} ({expected}) but its text is in {script}"
    return None


def _check_scripts_wide(info: SheetInfo, notes: list[str]) -> None:
    for col in info.columns:
        if col.lang and col.kind in ("text", "mixed"):
            note = _script_note(f"{info.name} column {col.name!r}", col.lang, col.script)
            if note:
                notes.append(note)


def _check_scripts_long(sheet: Sheet, lang_col: str, guess: TableGuess, notes: list[str]) -> None:
    by_lang: dict[str, list[str]] = {}
    for row in sheet.rows:
        code = language_code(cell_text(row.get(lang_col)) or "")
        if not code:
            continue
        for col in guess.speak:
            text = cell_text(row.get(col))
            if text:
                by_lang.setdefault(code, []).append(text)
    for code, texts in by_lang.items():
        note = _script_note(f"rows marked {code}", code, dominant_script(texts))
        if note:
            notes.append(note)


def _check_scripts_by_sheet(
    sheets: dict[str, SheetInfo], guess: TableGuess, notes: list[str]
) -> None:
    for code, info in sheets.items():
        texts = [s for c in info.columns if c.name in guess.speak for s in c.samples]
        note = _script_note(f"tab {info.name!r}", code, dominant_script(texts))
        if note:
            notes.append(note)


# ---------------------------------------------------------------- output


def _q(value: str) -> str:
    """A YAML-safe double-quoted string (JSON strings are valid YAML)."""
    return json.dumps(value, ensure_ascii=False)


def _project_name(stem: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", stem.casefold()).strip("-")
    return name if name and name[0].isalnum() else "my-project"


def _c(code: str, comment: str) -> str:
    """A YAML line with a comment lined up at a fixed column."""
    return f"{code:<40} # {comment}"


def draft_config(found: Inspection, draft_path: Path, today: dt.date | None = None) -> str:
    """The text of a draft config, with comments marking what a person must confirm."""
    today = today or dt.date.today()
    try:
        rel = os.path.relpath(found.path.resolve(), draft_path.resolve().parent)
    except ValueError:  # another drive on Windows
        rel = str(found.path.resolve())
    rel = rel.replace(os.sep, "/")
    lines = [
        f"# Draft made by `speakr2 inspect` from {found.path.name} on {today.isoformat()}.",
        "# Check every line marked CONFIRM, then save it as your project config.",
        "# It is a starting point: nothing has been generated or uploaded.",
        f"project: {_project_name(found.path.stem)}",
        "",
        "source:",
        f"  file: {_q(rel)}",
        _c(f"  layout: {found.layout}", f"CONFIRM: {found.layout_reason}"),
    ]
    if found.language_column and found.language_column != "Language":
        lines.append(f"  language_column: {_q(found.language_column)}")
    lines.append("  tables:")
    if not found.tables:
        lines += ["    items:", _c('      id: "ID"', "CONFIRM: no table found to speak")]
    for table in found.tables:
        lines.append(f"    {table.name}:")
        if table.tab is not None:
            lines.append(f"      tab: {_q(table.tab)}")
        if table.id_column:
            lines.append(_c(f"      id: {_q(table.id_column)}", "CONFIRM: unique id for each item"))
        else:
            lines.append(_c('      id: "ID"', "CONFIRM: no unique column found; add one"))
        if table.status:
            column, values = table.status
            shown = values or ["Needs change"]
            value = _q(shown[0]) if len(shown) == 1 else "[" + ", ".join(map(_q, shown)) + "]"
            skip = f"      # skip_when: {{ {_q(column)}: {value} }}"
            lines.append(_c(skip, "CONFIRM: rows to leave out"))

    lines += ["", "languages:"]
    for code, evidence in found.languages.items():
        name = LANGUAGES[code].name if code in LANGUAGES else code
        voice = DEFAULT_VOICES.get(code.split("-")[0])
        lines.append(_c(f"  {code}:", f"{name}, found from {evidence}"))
        if voice:
            lines += [
                "    engine: kokoro",
                _c(f"    voice: {voice}", "CONFIRM with a fluent speaker: speakr2 voices --sample"),
            ]
        else:
            lines += [
                _c(
                    "    engine: choose-an-engine", "CONFIRM: Kokoro has no voice for this language"
                ),
                "    voice: choose-a-voice",
            ]

    lines += [
        "",
        "audio: { format: mp3, bitrate: 64k, channels: 1, sample_rate: 24000, loudness: -16 }",
        "",
        "recipes:",
    ]
    groups: list[str] = []
    for table in found.tables:
        lines += [f"  {table.name}:", f"    table: {table.name}", "    steps:"]
        for i, column in enumerate(table.speak):
            if i:
                lines.append("      - pause: 0.5")
            lines.append(f"      - say: {_q('{' + column + '}')}")
        if not table.speak:
            lines.append(_c('      - say: "{Text}"', "CONFIRM: no text column found"))
        safe_groups = [g for g in table.groups if _latin_group(found, table, g)]
        folders = "".join(f"{{{g}|slug}}/" for g in safe_groups)
        id_part = f"{{{table.id_column}}}" if table.id_column else "{ID}"
        prefix = f"{table.name}/" if len(found.tables) > 1 else ""
        path = f"audio/{{lang}}/{prefix}{folders}{id_part}.mp3"
        lines.append(_c(f"    path: {_q(path)}", "CONFIRM: where each file goes"))
        groups += [g for g in safe_groups if g not in groups]
    lines.append("")
    if groups:
        group_line = f"groups: [{', '.join(map(_q, groups))}]"
        lines.append(_c(group_line, "CONFIRM: how uploads and reports are grouped"))
    else:
        lines.append("groups: []")
    lines += [
        "",
        "# Where to upload. Keys come from SPEAKR2_S3_* environment variables, never from here.",
        "# storage:",
        "#   kind: s3",
        "#   bucket: my-audio-bucket",
        "#   public_base_url: https://audio.example.com",
        "",
    ]
    return "\n".join(lines)


def _latin_group(found: Inspection, table: TableGuess, column: str) -> bool:
    for sheet in found.sheets:
        if sheet.name == table.sheet:
            for col in sheet.columns:
                if col.name == column:
                    return col.script in (None, "Latin")
    return True


def report(found: Inspection) -> str:
    """A readable description of the inspection, for the terminal."""
    out = [f"{found.path.name}: {len(found.sheets)} sheet(s)", ""]
    for sheet in found.sheets:
        out.append(f"{sheet.name}: {sheet.rows} row(s), {len(sheet.columns)} column(s)")
        width = max((len(c.name) for c in sheet.columns), default=0)
        for col in sheet.columns:
            samples = ", ".join(_short(s) for s in col.samples) or "-"
            tags = [col.role] if col.role else []
            if col.lang:
                tags.append(col.lang)
            if col.script:
                tags.append(col.script)
            tag = f"  [{' · '.join(tags)}]" if tags else ""
            out.append(f"  {col.name:<{width}}  {col.kind:<7}  {samples}{tag}")
        out.append("")
    out.append(f"Layout: {found.layout} ({found.layout_reason})")
    langs = ", ".join(
        f"{code} ({LANGUAGES[code].name if code in LANGUAGES else code}, from {why})"
        for code, why in found.languages.items()
    )
    out.append(f"Languages: {langs or 'none found'}")
    for table in found.tables:
        out.append(
            f"Table {table.name}: id {table.id_column or '(none found)'}; "
            f"speak {', '.join(table.speak) or '(nothing found)'}; "
            f"groups {', '.join(table.groups) or '(none)'}"
        )
    if found.notes:
        out.append("")
        out += [f"Note: {note}" for note in found.notes]
    return "\n".join(out)


def _short(text: str, limit: int = 24) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"
