from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from speakr2 import __version__
from speakr2.cli import EXIT_NOT_BUILT, EXIT_OK, EXIT_PROBLEMS, EXIT_USAGE, main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["--version"])
    assert info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_lists_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    for command in ("inspect", "validate", "voices", "generate", "upload", "verify", "run"):
        assert command in out


def test_command_required(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main([])
    assert info.value.code == EXIT_USAGE


def test_validate_good_config(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", "-c", str(quiz_dir / "quiz.yaml")]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Checked quiz-demo: en, hi, es" in out
    assert "0 error(s), 0 warning(s): ready to generate" in out


def test_validate_bad_config(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = quiz_dir / "quiz.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("speed: 0.92", "speed: -1"), "utf-8")
    assert main(["validate", "-c", str(path)]) == EXIT_PROBLEMS
    assert "languages.en.speed" in capsys.readouterr().err


def test_validate_missing_file(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (quiz_dir / "quiz.xlsx").unlink()
    assert main(["validate", "-c", str(quiz_dir / "quiz.yaml")]) == EXIT_PROBLEMS
    assert "source.file: file not found" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["run", "--yes"],
    ],
)
def test_unbuilt_commands_say_so(
    quiz_dir: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    code = main([*args, "-c", str(quiz_dir / "quiz.yaml")])
    assert code == EXIT_NOT_BUILT
    assert "not built yet" in capsys.readouterr().err


def test_upload_needs_storage(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = quiz_dir / "quiz.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: text.index("storage:")], encoding="utf-8")
    for command in ("upload", "verify"):
        assert main([command, "-c", str(path)]) == 1
        assert "the config has no storage section" in capsys.readouterr().err


def test_unknown_language(quiz_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["upload", "-c", str(quiz_dir / "quiz.yaml"), "--lang", "fr"])
    assert code == EXIT_USAGE
    assert "fr not in this config" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["Topic", "=Animals", "Topic="])
def test_bad_where(quiz_dir: Path, capsys: pytest.CaptureFixture[str], bad: str) -> None:
    code = main(["upload", "-c", str(quiz_dir / "quiz.yaml"), "--where", bad])
    assert code == EXIT_USAGE
    assert "Column=value" in capsys.readouterr().err


def test_python_dash_m(quiz_dir: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "speakr2", "validate", "-c", str(quiz_dir / "quiz.yaml")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "ready to generate" in result.stdout
