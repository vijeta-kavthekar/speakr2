from __future__ import annotations

from pathlib import Path

import pytest

from speakr2.cli import EXIT_OK, EXIT_USAGE, main
from speakr2.config import load_config
from speakr2.inspect import draft_config, inspect_file, report
from speakr2.tables import Table, load_tables
from tests.tables_data import WORD_TABS, write_phrases_csv, write_quiz_xlsx, write_xlsx


def draft_and_load(source: Path, folder: Path) -> tuple[str, dict[str, Table]]:
    """Inspect a file, write the draft unchanged, then load the config and its tables."""
    found = inspect_file(source)
    draft = folder / "speakr2.draft.yaml"
    text = draft_config(found, draft)
    draft.write_text(text, encoding="utf-8")
    config = load_config(draft)
    return text, dict(load_tables(config))


def test_wide_quiz(tmp_path: Path) -> None:
    found = inspect_file(write_quiz_xlsx(tmp_path / "quiz.xlsx"))

    assert found.layout == "wide"
    assert list(found.languages) == ["en", "hi", "es"]
    questions = found.tables[0]
    assert questions.name == "questions"
    assert questions.tab == "Questions"
    assert questions.id_column == "ID"
    assert questions.speak == ["Question", "Answer", "Fact"]
    assert questions.groups == ["Topic", "Level"]
    assert questions.status == ("Status", ["Needs change"])
    assert [t.name for t in found.tables] == ["questions", "intro"]
    assert found.notes == []

    text = report(found)
    assert "Questions: 5 row(s), 13 column(s)" in text
    assert "Question (hi)" in text
    assert "[speak · hi · Devanagari]" in text


def test_wide_quiz_draft_runs_unchanged(tmp_path: Path) -> None:
    text, tables = draft_and_load(write_quiz_xlsx(tmp_path / "quiz.xlsx"), tmp_path)
    assert "CONFIRM" in text
    assert 'path: "audio/{lang}/questions/{Topic|slug}/{Level|slug}/{ID}.mp3"' in text
    assert '# skip_when: { "Status": "Needs change" }' in text
    assert "voice: hf_alpha" in text
    assert len(tables) == 2


def test_long_two_languages(tmp_path: Path) -> None:
    """Acceptance: a differently shaped table (long, two languages) drafts a working config."""
    source = write_phrases_csv(tmp_path / "phrases.csv")
    found = inspect_file(source)
    assert found.layout == "long"
    assert found.language_column == "Language"
    assert list(found.languages) == ["en", "es"]
    assert found.tables[0].id_column == "Key"
    assert found.tables[0].speak == ["Phrase"]
    assert found.tables[0].groups == ["Category"]

    text, tables = draft_and_load(source, tmp_path)
    table = tables["phrases"]
    assert len(table.for_lang("en")) == 4
    assert table.for_lang("es")[2].text("Phrase") == "¿Dónde está la estación de tren?"
    assert "ef_dora" in text


def test_tabs(tmp_path: Path) -> None:
    source = write_xlsx(tmp_path / "words.xlsx", WORD_TABS)
    found = inspect_file(source)
    assert found.layout == "tabs"
    assert list(found.languages) == ["en", "hi"]
    assert found.tables[0].speak == ["Word", "Sentence"]
    _, tables = draft_and_load(source, tmp_path)
    assert len(tables["words"].for_lang("hi")) == 2


def test_single_language(tmp_path: Path) -> None:
    source = tmp_path / "lines.csv"
    source.write_text(
        "ID,Line\n1,¿Dónde está la biblioteca?\n2,La casa es grande y bonita.\n", encoding="utf-8"
    )
    found = inspect_file(source)
    assert list(found.languages) == ["es"]
    _, tables = draft_and_load(source, tmp_path)
    assert tables["lines"].for_lang("es")[0].text("Line") == "¿Dónde está la biblioteca?"


def test_wrong_script_is_noted(tmp_path: Path) -> None:
    source = tmp_path / "mixed.csv"
    source.write_text("ID,Text (en),Text (hi)\n1,Hello,Namaste\n2,Bye,Alvida\n", encoding="utf-8")
    found = inspect_file(source)
    assert any(
        "'Text (hi)' is meant to be hi (Devanagari) but its text is in Latin" in n
        for n in found.notes
    )


def test_cli_inspect(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = write_phrases_csv(tmp_path / "phrases.csv")
    out = tmp_path / "draft.yaml"
    assert main(["inspect", str(source), "--out", str(out)]) == EXIT_OK
    assert "Layout: long" in capsys.readouterr().out
    assert out.exists()
    assert main(["inspect", str(source), "--out", str(out)]) == EXIT_USAGE
    assert "already exists" in capsys.readouterr().err
    assert main(["inspect", str(source), "--out", str(out), "--force"]) == EXIT_OK
