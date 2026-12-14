from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from speakr2.config import load_config
from speakr2.lexicon import LexiconError, load_lexicon
from speakr2.validate import LONG_TEXT, Report, validate
from tests.tables_data import QUIZ_HEADER, complete_quiz_rows, write_quiz_xlsx

Rows = list[list[Any]]


def col(name: str) -> int:
    return QUIZ_HEADER.index(name)


def run(
    quiz_dir: Path,
    change_rows: Callable[[Rows], None] | None = None,
    change_config: Callable[[dict[str, Any]], None] | None = None,
    **kwargs: Any,
) -> Report:
    """Validate the example quiz after changing some cells or settings."""
    rows = complete_quiz_rows()
    if change_rows:
        change_rows(rows)
    write_quiz_xlsx(quiz_dir / "quiz.xlsx", rows)
    path = quiz_dir / "quiz.yaml"
    if change_config:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change_config(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
    return validate(load_config(path), **kwargs)


def messages(report: Report, check: str) -> list[str]:
    return [i.message for i in report.issues if i.check == check]


def test_example_is_clean(quiz_dir: Path) -> None:
    report = run(quiz_dir)
    assert report.ok
    assert report.of("warning") == []
    assert messages(report, "skipped") == [
        "items: 1 row(s) skipped because Status is 'Needs change' (en, hi, es)"
    ]
    # 4 rows (q-105 is skipped) x 3 thinking times, in each language.
    assert dict(report.files) == {"en": 12, "hi": 12, "es": 12}
    assert "ready to generate" in report.format()


def test_only_some_languages(quiz_dir: Path) -> None:
    report = run(quiz_dir, langs=["hi"])
    assert dict(report.files) == {"hi": 12}


def test_row_with_no_spanish_is_skipped_for_spanish_only(quiz_dir: Path) -> None:
    """Acceptance: a row with no Spanish text is skipped for Spanish only."""

    def blank_spanish(rows: Rows) -> None:
        for name in ("Question (es)", "Answer (es)", "Fact (es)"):
            rows[1][col(name)] = None

    report = run(quiz_dir, blank_spanish)
    assert report.ok
    assert messages(report, "missing-text") == [
        "Questions row 3 (es, id q-102): no text in es for recipe question; skipped for es only"
    ]
    assert dict(report.files) == {"en": 12, "hi": 12, "es": 9}


def test_partly_missing_text_is_an_error(quiz_dir: Path) -> None:
    def blank_fact(rows: Rows) -> None:
        rows[3][col("Fact (es)")] = None

    report = run(quiz_dir, blank_fact)
    assert not report.ok
    assert messages(report, "empty-text") == ["Questions row 5 (es, id q-104): Fact (es) is empty"]


def test_partly_missing_text_in_optional_language_is_a_warning(quiz_dir: Path) -> None:
    def blank_fact(rows: Rows) -> None:
        rows[3][col("Fact (es)")] = None

    def optional_es(data: dict[str, Any]) -> None:
        data["languages"]["es"]["optional"] = True

    report = run(quiz_dir, blank_fact, optional_es)
    assert report.ok
    assert [i.level for i in report.issues if i.check == "empty-text"] == ["warning"]
    assert report.files["es"] == 9


def test_latin_letters_in_hindi(quiz_dir: Path) -> None:
    """Acceptance: Latin letters in a Hindi column fail with the row and column named."""

    def mix(rows: Rows) -> None:
        rows[0][col("Answer (hi)")] = "Milk दूध"

    report = run(quiz_dir, mix)
    assert not report.ok
    assert messages(report, "wrong-script") == [
        "Questions row 2 Answer (hi): 'Milk' in Latin letters, but hi is written in Devanagari"
    ]


def test_devanagari_in_spanish(quiz_dir: Path) -> None:
    def mix(rows: Rows) -> None:
        rows[2][col("Answer (es)")] = "आठ"

    assert "Questions row 4 Answer (es)" in messages(run(quiz_dir, mix), "wrong-script")[0]


def test_word_list_allows_other_script(quiz_dir: Path) -> None:
    def mix(rows: Rows) -> None:
        rows[0][col("Fact (hi)")] = "बिल्लियों का DNA अलग होता है।"

    def hindi_words(data: dict[str, Any]) -> None:
        (quiz_dir / "lexicons" / "hi.txt").write_text("DNA = डी एन ए\n", encoding="utf-8")
        data["languages"]["hi"]["lexicon"] = "lexicons/hi.txt"

    assert not run(quiz_dir, mix).ok
    assert run(quiz_dir, mix, hindi_words).ok


def test_duplicate_id(quiz_dir: Path) -> None:
    def duplicate(rows: Rows) -> None:
        rows[2][col("ID")] = "q-101"

    report = run(quiz_dir, duplicate)
    assert messages(report, "duplicate-id") == [
        "items: id 'q-101' is used twice or more: Questions row 2, Questions row 4 (en, hi, es)"
    ]


def test_missing_id(quiz_dir: Path) -> None:
    def blank(rows: Rows) -> None:
        rows[0][col("ID")] = None

    assert messages(run(quiz_dir, blank), "missing-id") == [
        "Questions row 2 has no ID (en, hi, es)"
    ]


def test_two_rows_same_file(quiz_dir: Path) -> None:
    def short_path(data: dict[str, Any]) -> None:
        data["recipes"]["question"]["path"] = "audio/{lang}/{Topic|slug}/t{think}.mp3"

    report = run(quiz_dir, change_config=short_path)
    assert not report.ok
    same = messages(report, "same-file")
    assert "audio/en/animals/t3.mp3 would be written by question Questions row 2, " in same[0]


def test_path_that_cannot_be_made(quiz_dir: Path) -> None:
    def hindi_topic(rows: Rows) -> None:
        rows[0][col("Topic")] = "जानवर"

    assert messages(run(quiz_dir, hindi_topic), "path") == [
        "Questions row 2 (en, hi, es), recipe question: cannot make a file-safe name from 'जानवर'"
    ]


def test_unknown_column(quiz_dir: Path) -> None:
    def extra(data: dict[str, Any]) -> None:
        data["recipes"]["question"]["steps"].append({"say": "{Hint}"})

    assert (
        "recipes.question: no column 'Hint' in table items"
        in messages(run(quiz_dir, change_config=extra), "column")[0]
    )


def test_digits_and_long_text(quiz_dir: Path) -> None:
    def change(rows: Rows) -> None:
        rows[2][col("Answer (en)")] = "8"
        rows[0][col("Fact (en)")] = "Cats sleep. " * (LONG_TEXT // 10)

    report = run(quiz_dir, change)
    assert report.ok
    assert messages(report, "digits") == [
        "Questions row 4 Answer (en): 8 in spoken text; writing numbers as words is safest"
    ]
    assert "it will be split at sentence ends" in messages(report, "long-text")[0]


def test_unknown_words(quiz_dir: Path) -> None:
    def names(rows: Rows) -> None:
        rows[0][col("Fact (en)")] = "A cat called Zuri lives in Zanzibar. Cats love NASA."
        rows[1][col("Fact (en)")] = "Zuri likes milk."

    report = run(quiz_dir, names)
    assert report.ok
    # Words that open a sentence ("Cats", "Zuri" in row 3) are not suspected names.
    assert messages(report, "unknown-word") == [
        "'Zuri' (en) is not in the word list: Questions row 2 Fact (en)",
        "'Zanzibar' (en) is not in the word list: Questions row 2 Fact (en)",
        "'NASA' (en) is not in the word list: Questions row 2 Fact (en)",
    ]

    (quiz_dir / "lexicons" / "en.txt").write_text(
        "# names\nZanzibar\nZuri\nNASA = nassa\n", encoding="utf-8"
    )
    assert messages(run(quiz_dir, names), "unknown-word") == []


def test_engine_word_check(quiz_dir: Path) -> None:
    def known(lang: str, word: str) -> bool:
        return word.casefold() != "elephant"

    report = run(quiz_dir, word_check=known)
    assert messages(report, "unknown-word")[0].startswith("'elephant' (en) is not in the word list")


def test_shared_text_fallback_warns(tmp_path: Path) -> None:
    (tmp_path / "lines.csv").write_text(
        "ID,Line (en),Line (hi),Line\nhello,Hello,नमस्ते,Hola\n", encoding="utf-8"
    )
    config = {
        "project": "lines",
        "source": {"file": "lines.csv", "tables": {"lines": {"id": "ID"}}},
        "languages": {code: {"engine": "fake", "voice": "v"} for code in ("en", "hi", "es")},
        "recipes": {
            "line": {"table": "lines", "steps": [{"say": "{Line}"}], "path": "{lang}/{ID}.mp3"}
        },
    }
    path = tmp_path / "lines.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    report = validate(load_config(path))
    assert report.ok
    assert messages(report, "shared-text") == [
        "lines: no Line (es) column; the shared Line text is used for es"
    ]


def test_fixed_text_in_recipe(quiz_dir: Path) -> None:
    def literal(data: dict[str, Any]) -> None:
        data["recipes"]["question"]["steps"].insert(0, {"say": "Question: {Question}"})

    assert (
        "read the same in every language"
        in messages(run(quiz_dir, change_config=literal), "fixed-text")[0]
    )


def test_missing_file(quiz_dir: Path) -> None:
    (quiz_dir / "sounds" / "tick.wav").unlink()
    report = validate(load_config(quiz_dir / "quiz.yaml"))
    assert messages(report, "missing-file") == ["sounds.tick: file not found: sounds/tick.wav"]


def test_report_limits_long_lists(quiz_dir: Path) -> None:
    def digits(rows: Rows) -> None:
        for row in rows:
            for name in ("Answer (en)", "Answer (es)"):
                row[col(name)] = "1"

    text = run(quiz_dir, digits).format(limit=3)
    assert "... and 5 more" in text


def test_lexicon_format(tmp_path: Path) -> None:
    path = tmp_path / "words.txt"
    path.write_text("# names\nNew Delhi = new DEL-ee\nZuri\n\n", encoding="utf-8")
    lexicon = load_lexicon(path)
    assert lexicon.entries == {"New Delhi": "new DEL-ee", "Zuri": None}
    assert "delhi" in lexicon and "ZURI" in lexicon
    path.write_text("Zuri =\n", encoding="utf-8")
    with pytest.raises(LexiconError, match="line 1"):
        load_lexicon(path)
