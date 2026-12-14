from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from speakr2.config import load_config
from speakr2.readers import ReaderError, read_sheets
from speakr2.tables import load_tables, split_language_column
from tests.tables_data import (
    WORD_TABS,
    write_phrases_csv,
    write_quiz_json,
    write_quiz_xlsx,
    write_xlsx,
)


def make_config(folder: Path, **source: Any) -> Path:
    tables = source.pop("tables", {"items": {"tab": "Questions", "id": "ID"}})
    langs = source.pop("languages", ["en", "hi", "es"])
    data = {
        "project": "t",
        "source": {**source, "tables": tables},
        "languages": {code: {"engine": "fake", "voice": "v"} for code in langs},
        "recipes": {
            "r": {"table": next(iter(tables)), "steps": [{"say": "x"}], "path": "{lang}/{ID}.mp3"}
        },
    }
    path = folder / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- sheets


def test_xlsx_sheets(tmp_path: Path) -> None:
    sheets = read_sheets(write_quiz_xlsx(tmp_path / "quiz.xlsx"))
    assert list(sheets) == ["Questions", "Intro"]
    questions = sheets["Questions"]
    assert questions.columns[:4] == ["ID", "Topic", "Level", "Status"]
    assert len(questions.rows) == 5
    assert questions.rows[0]["Level"] == 1
    assert questions.rows[3]["Fact (es)"] is None
    assert questions.location(0) == "Questions row 2"


def test_csv_bom_semicolon_and_line_breaks(tmp_path: Path) -> None:
    path = tmp_path / "lines.csv"
    path.write_bytes('﻿ID;Text\r\n1;"Hello,\nworld"\r\n\r\n2;  Hola  \r\n'.encode())
    sheet = read_sheets(path)["lines"]
    assert sheet.columns == ["ID", "Text"]
    assert [r["Text"] for r in sheet.rows] == ["Hello,\nworld", "Hola"]
    assert sheet.location(1) == "lines row 4"


def test_csv_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "old.csv"
    path.write_bytes("ID,Text\n1,Espa\xf1ol\n".encode("latin-1"))
    with pytest.raises(ReaderError, match="save the CSV as UTF-8"):
        read_sheets(path)


def test_json(tmp_path: Path) -> None:
    sheet = read_sheets(write_quiz_json(tmp_path / "quiz.json"))["quiz"]
    assert sheet.rows[1]["Answer (hi)"] == "हाथी"
    assert sheet.location(0) == "quiz item 1"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"a": 1}', "list of objects"),
        ("[1, 2]", "item 1 is not an object"),
        ('[{"a": {"b": 1}}]', "nested values"),
        ("[{", "not valid JSON"),
    ],
)
def test_bad_json(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ReaderError, match=message):
        read_sheets(path)


def test_duplicate_header(tmp_path: Path) -> None:
    path = tmp_path / "dup.csv"
    path.write_text("ID,Text,text\n1,a,b\n", encoding="utf-8")
    with pytest.raises(ReaderError, match="appears twice"):
        read_sheets(path)


def test_unsupported_and_missing(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hi", encoding="utf-8")
    with pytest.raises(ReaderError, match="unsupported file type"):
        read_sheets(tmp_path / "notes.txt")
    with pytest.raises(ReaderError, match="file not found"):
        read_sheets(tmp_path / "nope.xlsx")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Question (hi)", ("Question", "hi")),
        ("Question (Hindi)", ("Question", "hi")),
        ("Fun fact [ES]", ("Fun fact", "es")),
        ("Notes (internal)", None),
        ("Question", None),
        ("(hi)", None),
    ],
)
def test_split_language_column(name: str, expected: tuple[str, str] | None) -> None:
    assert split_language_column(name) == expected


# ---------------------------------------------------------------- layouts


def test_wide_layout(tmp_path: Path) -> None:
    write_quiz_xlsx(tmp_path / "quiz.xlsx")
    config = load_config(
        make_config(
            tmp_path,
            file="quiz.xlsx",
            tables={
                "items": {"tab": "Questions", "id": "ID", "skip_when": {"Status": "needs change"}}
            },
        )
    )
    table = load_tables(config)["items"]
    assert table.columns == ["ID", "Topic", "Level", "Status", "Question", "Answer", "Fact"]
    assert [len(table.for_lang(code)) for code in ("en", "hi", "es")] == [5, 5, 5]

    hi = table.for_lang("hi")[1]
    assert (hi.id, hi.text("Answer"), hi.text("Topic"), hi.text("Level")) == (
        "q-102",
        "हाथी",
        "Animals",
        "1",
    )
    assert table.for_lang("es")[3].text("Fact") is None
    assert table.for_lang("en")[3].text("Fact") == "Plants turn light into food."
    skipped = [(r.lang, r.id, r.skip_reason) for r in table.rows if r.skip_reason]
    assert skipped == [(code, "q-105", "Status is 'Needs change'") for code in ("en", "hi", "es")]


def test_wide_only_some_languages(tmp_path: Path) -> None:
    write_quiz_xlsx(tmp_path / "quiz.xlsx")
    config = load_config(make_config(tmp_path, file="quiz.xlsx"))
    table = load_tables(config, ["hi"])["items"]
    assert {r.lang for r in table.rows} == {"hi"}


def test_wide_unlisted_language_is_noted(tmp_path: Path) -> None:
    write_quiz_xlsx(tmp_path / "quiz.xlsx")
    config = load_config(make_config(tmp_path, file="quiz.xlsx", languages=["en", "hi"]))
    table = load_tables(config)["items"]
    assert "3 column(s) for language 'es', which the config does not list" in table.notes
    assert {r.lang for r in table.rows} == {"en", "hi"}


def test_wide_json(tmp_path: Path) -> None:
    write_quiz_json(tmp_path / "quiz.json")
    config = load_config(make_config(tmp_path, file="quiz.json", tables={"items": {"id": "ID"}}))
    assert load_tables(config)["items"].for_lang("es")[2].text("Answer") == "Ocho"


def test_long_layout(tmp_path: Path) -> None:
    path = write_phrases_csv(tmp_path / "phrases.csv")
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write("p-5,Klingon,Travel,nuqneH\n")
    config = load_config(
        make_config(
            tmp_path,
            file="phrases.csv",
            layout="long",
            languages=["en", "es"],
            tables={"phrases": {"id": "Key"}},
        )
    )
    table = load_tables(config)["phrases"]
    assert table.columns == ["Key", "Category", "Phrase"]
    assert [r.id for r in table.for_lang("es")] == ["p-1", "p-2", "p-3", "p-4"]
    assert table.for_lang("es")[0].text("Phrase") == "Buenos días, ¿cómo estás?"
    assert "1 row(s) with language 'Klingon', which is not a known language" in table.notes


def test_long_needs_language_column(tmp_path: Path) -> None:
    write_phrases_csv(tmp_path / "phrases.csv")
    config = load_config(
        make_config(
            tmp_path,
            file="phrases.csv",
            layout="long",
            language_column="Lang",
            tables={"phrases": {"id": "Key"}},
        )
    )
    with pytest.raises(ReaderError, match="no language column 'Lang'"):
        load_tables(config)


def test_tabs_layout(tmp_path: Path) -> None:
    write_xlsx(tmp_path / "words.xlsx", WORD_TABS)
    config = load_config(
        make_config(tmp_path, file="words.xlsx", layout="tabs", tables={"words": {"id": "ID"}})
    )
    table = load_tables(config)["words"]
    assert table.for_lang("hi")[0].text("Word") == "नदी"
    assert table.for_lang("en")[1].text("Sentence") == "The moon is bright."
    assert table.for_lang("es") == []
    assert "no tab 'es' for language 'es' in words.xlsx; it has no rows" in table.notes


def test_tabs_named_by_language_name(tmp_path: Path) -> None:
    write_xlsx(tmp_path / "words.xlsx", {"English": WORD_TABS["en"], "Hindi": WORD_TABS["hi"]})
    config = load_config(
        make_config(
            tmp_path,
            file="words.xlsx",
            layout="tabs",
            languages=["en", "hi"],
            tables={"words": {"id": "ID"}},
        )
    )
    assert len(load_tables(config)["words"].for_lang("hi")) == 2


def test_tabs_pattern(tmp_path: Path) -> None:
    write_xlsx(tmp_path / "words.xlsx", {"Words en": WORD_TABS["en"], "Words hi": WORD_TABS["hi"]})
    config = load_config(
        make_config(
            tmp_path,
            file="words.xlsx",
            layout="tabs",
            languages=["en", "hi"],
            tables={"words": {"id": "ID", "tab": "Words {lang}"}},
        )
    )
    assert len(load_tables(config)["words"].for_lang("en")) == 2


def test_sheet_errors(tmp_path: Path) -> None:
    write_quiz_xlsx(tmp_path / "quiz.xlsx")
    config = load_config(make_config(tmp_path, file="quiz.xlsx", tables={"items": {"id": "ID"}}))
    with pytest.raises(ReaderError, match="has several tabs"):
        load_tables(config)
    config = load_config(
        make_config(tmp_path, file="quiz.xlsx", tables={"items": {"tab": "Qs", "id": "ID"}})
    )
    with pytest.raises(ReaderError, match="no tab 'Qs'"):
        load_tables(config)
    config = load_config(
        make_config(
            tmp_path, file="quiz.xlsx", tables={"items": {"tab": "Questions", "id": "Code"}}
        )
    )
    with pytest.raises(ReaderError, match="no id column 'Code'"):
        load_tables(config)
    config = load_config(
        make_config(
            tmp_path,
            file="quiz.xlsx",
            tables={"items": {"tab": "Questions", "id": "ID", "skip_when": {"State": "x"}}},
        )
    )
    with pytest.raises(ReaderError, match="skip_when names column 'State'"):
        load_tables(config)
