"""``speakr2 validate``: check every row in every language before any audio is made.

Errors block a run; warnings and info do not. The checks follow the table in
SPEC.md (Step details, 2. Validate).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from speakr2 import template
from speakr2.config import Config, SayStep, missing_files
from speakr2.engines import EngineError, get_engine
from speakr2.jobs import jobs_for, path_columns, say_columns
from speakr2.lexicon import Lexicon, LexiconError, load_lexicon
from speakr2.readers import ReaderError
from speakr2.scripts.detect import expected_script, script_counts
from speakr2.sounds import SoundError, read_wav_info
from speakr2.tables import Row, Table, load_tables

__all__ = ["LONG_TEXT", "Issue", "Report", "validate"]

Level = Literal["error", "warning", "info"]

#: Text longer than this many characters is split at sentence ends; validate warns.
LONG_TEXT = 300

#: A word checker: given a language and a word, does the voice know it?
#: Engines supply one from step 4 on; until then only the word list and simple rules apply.
WordCheck = Callable[[str, str], bool]

# Apostrophes inside words: ' and the typographic \u2019.
_WORD = re.compile("[^\\W\\d_]+(?:['\u2019-][^\\W\\d_]+)*")
_DIGITS = re.compile(r"\d+(?:[.,:]\d+)*")
# Text before a word that opens a sentence: nothing, or an end mark, then opening quotes.
_SENTENCE_START = re.compile("(^|[.!?:\u2026]\\s*)[\"'\u201c\u2018(\u00bf\u00a1\u00ab]*$")


@dataclass(frozen=True)
class Issue:
    level: Level
    check: str
    message: str
    lang: str | None = None


@dataclass
class Report:
    project: str
    langs: list[str]
    issues: list[Issue] = field(default_factory=list)
    #: Distinct files each language would make.
    files: Counter[str] = field(default_factory=Counter)

    def add(self, level: Level, check: str, message: str, lang: str | None = None) -> None:
        self.issues.append(Issue(level, check, message, lang))

    def of(self, level: Level) -> list[Issue]:
        return [i for i in self.issues if i.level == level]

    @property
    def ok(self) -> bool:
        return not self.of("error")

    def format(self, limit: int = 20) -> str:
        lines = [f"Checked {self.project}: {', '.join(self.langs)}"]
        titles: dict[Level, str] = {"error": "ERRORS", "warning": "WARNINGS", "info": "INFO"}
        for level, title in titles.items():
            issues = self.of(level)
            if not issues:
                continue
            lines += ["", f"{title} ({len(issues)})"]
            by_check: dict[str, list[Issue]] = defaultdict(list)
            for issue in issues:
                by_check[issue.check].append(issue)
            width = max(map(len, by_check))
            for check, group in by_check.items():
                for issue in group[:limit]:
                    lines.append(f"  {check:<{width}}  {issue.message}")
                if len(group) > limit:
                    lines.append(f"  {'':<{width}}  ... and {len(group) - limit} more")
        if self.files:
            counts = ", ".join(f"{lang} {self.files[lang]}" for lang in self.langs)
            lines += ["", f"Files to make: {counts}"]
        errors, warnings = len(self.of("error")), len(self.of("warning"))
        verdict = "fix the errors before generating" if errors else "ready to generate"
        lines += ["", f"Result: {errors} error(s), {warnings} warning(s): {verdict}."]
        return "\n".join(lines)


def validate(
    config: Config, langs: Iterable[str] | None = None, word_check: WordCheck | None = None
) -> Report:
    """Check the config's files, tables and every row that would be spoken."""
    wanted = list(langs) if langs is not None else list(config.languages)
    report = Report(config.project, wanted)

    for problem in missing_files(config):
        report.add("error", "missing-file", problem)
    if not report.ok:
        return report
    _check_sounds(config, report)

    lexicons: dict[str, Lexicon] = {}
    for lang in wanted:
        spec = config.languages[lang]
        try:
            lexicons[lang] = (
                load_lexicon(config.resolve(spec.lexicon)) if spec.lexicon else Lexicon()
            )
        except LexiconError as exc:
            report.add("error", "word-list", str(exc), lang)
    _check_voices(config, wanted, report)
    _check_fixed_text(config, report)

    try:
        tables = load_tables(config, wanted)
    except ReaderError as exc:
        report.add("error", "table", str(exc))
        return report
    for table in tables.values():
        for note in table.notes:
            report.add("warning", "table", f"{table.name}: {note}")
        for lang, columns in table.fallbacks.items():
            report.add(
                "warning",
                "shared-text",
                f"{table.name}: no {', '.join(f'{c} ({lang})' for c in columns)} column; "
                f"the shared {', '.join(columns)} text is used for {lang}",
                lang,
            )
        _check_ids(table, report)
        _report_skips(table, report)

    paths: dict[str, list[str]] = defaultdict(list)
    bad_paths: dict[tuple[str, str, str], dict[str, None]] = defaultdict(dict)
    spoken: dict[str, set[str]] = defaultdict(set)
    for name, recipe in config.recipes.items():
        table = tables[recipe.table]
        say_cols = say_columns(config, recipe)
        unknown = [c for c in say_cols + path_columns(config, recipe) if c not in table.columns]
        if unknown:
            for column in dict.fromkeys(unknown):
                report.add(
                    "error",
                    "column",
                    f"recipes.{name}: no column {column!r} in table {table.name} "
                    f"(columns: {', '.join(table.columns)})",
                )
            continue
        spoken[table.name].update(say_cols)
        missing_rows = _check_text_present(name, table, say_cols, config, report)
        for job in jobs_for(config, name, table, wanted):
            row = job.row
            if row.skip_reason or (row.lang, row.location) in missing_rows:
                continue
            try:
                path = template.render(recipe.path, job.values())
            except template.TemplateError as exc:
                bad_paths[(name, row.location, str(exc))][row.lang] = None
                continue
            owner = f"{name} {row.location}"
            if owner not in paths[path]:
                paths[path].append(owner)
            report.files[row.lang] += 1

    for (name, location, problem), langs_hit in bad_paths.items():
        shown = ", ".join(langs_hit)
        report.add("error", "path", f"{location} ({shown}), recipe {name}: {problem}")
    for path, owners in paths.items():
        if len(owners) > 1:
            report.add("error", "same-file", f"{path} would be written by {', '.join(owners)}")

    for table_name, spoken_columns in spoken.items():
        _check_cells(
            tables[table_name], sorted(spoken_columns), config, lexicons, word_check, report
        )
    return report


# ---------------------------------------------------------------- checks


def _check_sounds(config: Config, report: Report) -> None:
    """Every sound a recipe names exists for every variant, and every sound file is usable."""
    for name, recipe in config.recipes.items():
        variant = recipe.for_each_variant
        if variant is None:
            continue
        for sound in recipe.sound_names():
            if not template.placeholders(sound):
                continue
            for value in config.variants[variant]:
                picked = template.render(sound, {variant: value})
                if picked not in config.sounds:
                    report.add(
                        "error",
                        "sound",
                        f"recipes.{name}, {variant}={value}: no sound {picked!r} in sounds "
                        f"(from {sound!r})",
                    )
    for name, file in config.sounds.items():
        try:
            read_wav_info(config.resolve(file))
        except SoundError as exc:
            report.add("error", "sound", f"sounds.{name}: {exc}")


def _check_voices(config: Config, langs: list[str], report: Report) -> None:
    for lang in langs:
        spec = config.languages[lang]
        try:
            problem = get_engine(spec.engine).check_voice(lang, spec.voice)
        except EngineError as exc:
            problem = str(exc)
        if problem:
            report.add("error", "voice", f"languages.{lang}: {problem}", lang)


def _check_fixed_text(config: Config, report: Report) -> None:
    for name, recipe in config.recipes.items():
        for step in recipe.steps:
            if not isinstance(step, SayStep):
                continue
            literal = "".join(p for p in template.parse(step.say) if isinstance(p, str))
            if _WORD.search(literal):
                report.add(
                    "warning",
                    "fixed-text",
                    f"recipes.{name}: {step.say!r} has words in the recipe itself, which are "
                    "read the same in every language; put fixed lines in a table instead",
                )


def _check_ids(table: Table, report: Report) -> None:
    by_id: dict[tuple[str, str], list[str]] = defaultdict(list)
    blank: dict[str, list[str]] = defaultdict(list)
    for row in table.rows:
        if not row.id:
            blank[row.location].append(row.lang)
        else:
            by_id[(row.lang, row.id)].append(row.location)
    for location, langs in blank.items():
        report.add("error", "missing-id", f"{location} has no {table.spec.id} ({', '.join(langs)})")
    duplicates: dict[tuple[str, tuple[str, ...]], list[str]] = defaultdict(list)
    for (lang, row_id), locations in by_id.items():
        if len(locations) > 1:
            duplicates[(row_id, tuple(locations))].append(lang)
    for (row_id, places), langs in duplicates.items():
        report.add(
            "error",
            "duplicate-id",
            f"{table.name}: id {row_id!r} is used twice or more: {', '.join(places)} "
            f"({', '.join(langs)})",
        )


def _report_skips(table: Table, report: Report) -> None:
    reasons: dict[str, set[str]] = defaultdict(set)
    langs: dict[str, dict[str, None]] = defaultdict(dict)
    for row in table.rows:
        if row.skip_reason:
            reasons[row.skip_reason].add(row.location)
            langs[row.skip_reason][row.lang] = None
    for reason, locations in reasons.items():
        report.add(
            "info",
            "skipped",
            f"{table.name}: {len(locations)} row(s) skipped because {reason} "
            f"({', '.join(langs[reason])})",
        )


def _check_text_present(
    recipe: str, table: Table, columns: list[str], config: Config, report: Report
) -> set[tuple[str, str]]:
    """Report empty spoken text; return rows with no text at all in a language."""
    skipped_rows: set[tuple[str, str]] = set()
    if not columns:
        return skipped_rows
    for row in table.rows:
        if row.skip_reason:
            continue
        empty = [c for c in columns if row.text(c) is None]
        if not empty:
            continue
        where = f"{row.location} ({row.lang}, id {row.id or '?'})"
        if len(empty) == len(columns):
            skipped_rows.add((row.lang, row.location))
            report.add(
                "warning",
                "missing-text",
                f"{where}: no text in {row.lang} for recipe {recipe}; skipped for {row.lang} only",
                row.lang,
            )
        else:
            optional = config.languages[row.lang].optional
            report.add(
                "warning" if optional else "error",
                "empty-text",
                f"{where}: {', '.join(_label(c, row.lang, config) for c in empty)} is empty",
                row.lang,
            )
            if optional:
                skipped_rows.add((row.lang, row.location))
    return skipped_rows


def _label(column: str, lang: str, config: Config) -> str:
    """How a person finds the column in their spreadsheet."""
    return f"{column} ({lang})" if config.source.layout == "wide" else column


def _check_cells(
    table: Table,
    columns: list[str],
    config: Config,
    lexicons: dict[str, Lexicon],
    word_check: WordCheck | None,
    report: Report,
) -> None:
    unknown: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in table.rows:
        if row.skip_reason or row.lang not in lexicons:
            continue
        lexicon = lexicons[row.lang]
        expected = expected_script(row.lang)
        for column in columns:
            text = row.text(column)
            if text is None:
                continue
            where = f"{row.location} {_label(column, row.lang, config)}"
            if expected:
                _check_script(text, expected, lexicon, where, row, report)
            digits = _DIGITS.findall(text)
            if digits:
                report.add(
                    "warning",
                    "digits",
                    f"{where}: {', '.join(digits[:3])} in spoken text; writing numbers as words "
                    "is safest",
                    row.lang,
                )
            if len(text) > LONG_TEXT:
                report.add(
                    "warning",
                    "long-text",
                    f"{where}: {len(text)} characters; it will be split at sentence ends",
                    row.lang,
                )
            if expected in (None, "Latin"):
                for word in _suspect_words(text, lexicon, row.lang, word_check):
                    unknown[(row.lang, word)].append(where)
    for (lang, word), places in unknown.items():
        more = f" and {len(places) - 1} more" if len(places) > 1 else ""
        report.add(
            "warning",
            "unknown-word",
            f"{word!r} ({lang}) is not in the word list: {places[0]}{more}",
            lang,
        )


def _check_script(
    text: str, expected: str, lexicon: Lexicon, where: str, row: Row, report: Report
) -> None:
    foreign: dict[str, list[str]] = defaultdict(list)
    for match in _WORD.finditer(text):
        word = match.group(0)
        scripts = set(script_counts(word)) - {expected}
        if scripts and word not in lexicon:
            foreign[sorted(scripts)[0]].append(word)
    for script, words in foreign.items():
        shown = ", ".join(repr(w) for w in list(dict.fromkeys(words))[:3])
        report.add(
            "error",
            "wrong-script",
            f"{where}: {shown} in {script} letters, but {row.lang} is written in {expected}",
            row.lang,
        )


def _suspect_words(
    text: str, lexicon: Lexicon, lang: str, word_check: WordCheck | None
) -> list[str]:
    """Words the voice may not say well: names mid-sentence and capital-letter abbreviations."""
    found = []
    for match in _WORD.finditer(text):
        word = match.group(0)
        if word in lexicon or word == "I":
            continue
        if word_check is not None:
            if not word_check(lang, word):
                found.append(word)
            continue
        abbreviation = len(word) > 1 and word.isupper()
        opens_sentence = bool(_SENTENCE_START.search(text[: match.start()]))
        if abbreviation or (word[0].isupper() and not opens_sentence):
            found.append(word)
    return found
