from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

import speakr2.engines as engines
from speakr2 import paths
from speakr2.config import Config, load_config
from speakr2.engines import EngineError
from speakr2.engines.fake import FakeEngine
from speakr2.generate import GenerateError, Result, generate
from tests.conftest import write_tone
from tests.tables_data import QUIZ_HEADER, complete_quiz_rows, write_quiz_xlsx

pytestmark = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)

Rows = list[list[Any]]


@pytest.fixture(autouse=True)
def fresh_engines() -> Iterator[None]:
    engines._made.clear()
    yield
    engines._made.clear()


def fake_engine() -> FakeEngine:
    engine = engines.get_engine("fake")
    assert isinstance(engine, FakeEngine)
    return engine


@pytest.fixture
def quiz(quiz_dir: Path) -> Callable[..., Config]:
    """The example quiz with the fake engine; call it again after changing cells or settings."""

    def make(
        change_rows: Callable[[Rows], None] | None = None,
        change_config: Callable[[dict[str, Any]], None] | None = None,
    ) -> Config:
        rows = complete_quiz_rows()
        if change_rows:
            change_rows(rows)
        write_quiz_xlsx(quiz_dir / "quiz.xlsx", rows)
        path = quiz_dir / "quiz.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for spec in data["languages"].values():
            spec["engine"] = "fake"
        if change_config:
            change_config(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), "utf-8")
        return load_config(path)

    return make


def statuses(result: Result, lang: str | None = None) -> dict[str, int]:
    found: dict[str, int] = {}
    for entry in result.entries:
        if lang in (None, entry.lang):
            found[entry.status] = found.get(entry.status, 0) + 1
    return found


def col(name: str) -> int:
    return QUIZ_HEADER.index(name)


def test_first_run_makes_every_file(quiz: Callable[..., Config]) -> None:
    config = quiz()
    result = generate(config)
    # 4 rows (q-105 is skipped) x 3 thinking times x 3 languages.
    assert statuses(result) == {"new": 36}
    # Question, answer and fact of 4 rows in 3 languages; each spoken once, not once per variant.
    assert result.spoken == 36
    assert len(fake_engine().calls) == 36

    files = paths.files_dir(config)
    first = files / "audio/hi/animals/l1/q-101-t3.mp3"
    assert first.is_file()
    assert {e.path for e in result.entries if e.lang == "es"} >= {"audio/es/plants/l1/q-104-t8.mp3"}
    state = json.loads(paths.state_file(config).read_text(encoding="utf-8"))
    assert state["files"]["audio/hi/animals/l1/q-101-t3.mp3"]["row_id"] == "q-101"
    entry = next(e for e in result.entries if e.path == "audio/hi/animals/l1/q-101-t3.mp3")
    assert entry.groups == {"Topic": "Animals", "Level": "1"}
    assert entry.variant == "think=3"
    assert entry.size == first.stat().st_size


def test_thinking_time_shapes_the_file(quiz: Callable[..., Config]) -> None:
    result = generate(quiz())
    by_path = {e.path: e.duration for e in result.entries}
    t3 = by_path["audio/en/animals/l1/q-101-t3.mp3"]
    t8 = by_path["audio/en/animals/l1/q-101-t8.mp3"]
    assert t8 - t3 == pytest.approx(5.0, abs=0.01)


def test_nothing_changed_means_nothing_made(quiz: Callable[..., Config]) -> None:
    """Acceptance: running again with nothing changed generates 0 files."""
    generate(quiz())
    engines._made.clear()
    result = generate(quiz())
    assert statuses(result) == {"unchanged": 36}
    assert result.spoken == 0
    assert fake_engine().calls == []


def test_one_hindi_answer_changes_three_files(quiz: Callable[..., Config]) -> None:
    """Acceptance: editing one Hindi answer remakes only that item's Hindi files."""
    generate(quiz())

    def edit(rows: Rows) -> None:
        rows[2][col("Answer (hi)")] = "आठ पैर"

    engines._made.clear()
    result = generate(quiz(edit))
    changed = sorted(e.path for e in result.entries if e.status == "changed")
    assert changed == [
        "audio/hi/animals/l2/q-103-t3.mp3",
        "audio/hi/animals/l2/q-103-t5.mp3",
        "audio/hi/animals/l2/q-103-t8.mp3",
    ]
    assert statuses(result) == {"changed": 3, "unchanged": 33}
    assert [call[0] for call in fake_engine().calls] == ["आठ पैर"]


def test_row_with_no_spanish(quiz: Callable[..., Config]) -> None:
    """Acceptance: a row with no Spanish text is skipped for Spanish only, as missing-text."""

    def blank(rows: Rows) -> None:
        for name in ("Question (es)", "Answer (es)", "Fact (es)"):
            rows[1][col(name)] = None

    result = generate(quiz(blank))
    assert statuses(result, "es") == {"new": 9, "missing-text": 3}
    assert statuses(result, "hi") == {"new": 12}
    missing = [e for e in result.entries if e.status == "missing-text"]
    assert {e.row_id for e in missing} == {"q-102"}


def test_filters(quiz: Callable[..., Config]) -> None:
    result = generate(quiz(), ["hi"], {"Topic": "animals", "Level": "1"})
    assert sorted(e.path for e in result.entries) == [
        f"audio/hi/animals/l1/{item}-t{t}.mp3" for item in ("q-101", "q-102") for t in (3, 5, 8)
    ]
    with pytest.raises(GenerateError, match="no table has a column 'Colour'"):
        generate(quiz(), where={"Colour": "red"})


def test_sample_goes_to_preview(quiz: Callable[..., Config]) -> None:
    config = quiz()
    result = generate(config, sample=2)
    assert statuses(result) == {"preview": 6}
    assert len(list(paths.preview_dir(config).rglob("*.mp3"))) == 6
    assert not paths.state_file(config).exists()
    # A preview does not count as generated: the real run still makes everything.
    assert statuses(generate(config)) == {"new": 36}


def test_force_rebuilds_from_the_line_cache(quiz: Callable[..., Config]) -> None:
    generate(quiz())
    engines._made.clear()
    result = generate(quiz(), force=True)
    assert statuses(result) == {"changed": 36}
    assert result.spoken == 0


def test_deleted_file_is_remade(quiz: Callable[..., Config]) -> None:
    config = quiz()
    generate(config)
    (paths.files_dir(config) / "audio/en/plants/l1/q-104-t5.mp3").unlink()
    result = generate(quiz())
    assert [e.path for e in result.entries if e.status != "unchanged"] == [
        "audio/en/plants/l1/q-104-t5.mp3"
    ]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d, folder: d["languages"]["es"].update(speed=1.1), {"es": 12}),
        (lambda d, folder: d["audio"].update(bitrate="64k"), {"en": 12, "hi": 12, "es": 12}),
        (
            lambda d, folder: (folder / "lexicons" / "en.txt").write_text("Zuri\n", "utf-8"),
            {"en": 12},
        ),
        (
            lambda d, folder: write_tone(folder / "sounds" / "chime.wav", 440, 0.4),
            {"en": 12, "hi": 12, "es": 12},
        ),
        (lambda d, folder: d["languages"]["hi"].update(voice="hm_psi"), {"hi": 12}),
    ],
)
def test_what_counts_as_a_change(
    quiz: Callable[..., Config], quiz_dir: Path, change: Any, expected: dict[str, int]
) -> None:
    generate(quiz())
    result = generate(quiz(change_config=lambda d: change(d, quiz_dir)))
    changed: dict[str, int] = {}
    for entry in result.entries:
        if entry.status == "changed":
            changed[entry.lang] = changed.get(entry.lang, 0) + 1
    assert changed == expected


def test_validation_errors_stop_generation(quiz: Callable[..., Config]) -> None:
    def mix(rows: Rows) -> None:
        rows[0][col("Answer (hi)")] = "Milk"

    with pytest.raises(GenerateError, match="validation found 1 error") as info:
        generate(quiz(mix))
    assert info.value.report is not None


def test_a_failing_line_fails_only_its_files(
    quiz: Callable[..., Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FakeEngine.speak

    def speak(self: FakeEngine, text: str, **kwargs: Any) -> Any:
        if text == "Ocho":
            raise EngineError("voice broke")
        return original(self, text, **kwargs)

    monkeypatch.setattr(FakeEngine, "speak", speak)
    result = generate(quiz())
    assert not result.ok
    failed = [e for e in result.entries if e.status == "failed"]
    assert {e.path for e in failed} == {f"audio/es/animals/l2/q-103-t{t}.mp3" for t in (3, 5, 8)}
    assert failed[0].error == "voice broke"
    # Failed files are not recorded, so the next run tries them again.
    monkeypatch.setattr(FakeEngine, "speak", original)
    assert statuses(generate(quiz())) == {"unchanged": 33, "new": 3}


def test_cli_generate(quiz: Callable[..., Config], capsys: pytest.CaptureFixture[str]) -> None:
    from speakr2.cli import main

    config = quiz()
    config_path = config.base_dir / "quiz.yaml"
    assert main(["generate", "-c", str(config_path), "--lang", "hi"]) == 0
    out = capsys.readouterr().out
    assert "hi: 12 new" in out
    assert "Made 12 file(s); spoke 12 new line(s)." in out
    assert main(["generate", "-c", str(config_path), "--sample", "0"]) == 2
