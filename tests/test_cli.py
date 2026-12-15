from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from speakr2 import __version__
from speakr2.cli import EXIT_OK, EXIT_PROBLEMS, EXIT_USAGE, main

needs_ffmpeg = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)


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


@needs_ffmpeg
def test_run_dry_run_reports_and_writes_outputs(
    quiz_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import boto3
    import yaml
    from moto import mock_aws

    # The fake engine keeps this a CLI wiring test: it must not download a voice model
    # or need a speech engine installed on the CI runner.
    path = quiz_dir / "quiz.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for spec in data["languages"].values():
        spec["engine"] = "fake"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    monkeypatch.setenv("SPEAKR2_S3_ENDPOINT", "https://s3.us-east-1.amazonaws.com")
    monkeypatch.setenv("SPEAKR2_S3_KEY_ID", "test")
    monkeypatch.setenv("SPEAKR2_S3_SECRET", "test")
    with mock_aws():
        boto3.client(
            "s3",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        ).create_bucket(Bucket="my-audio-bucket")
        code = main(["run", "-c", str(quiz_dir / "quiz.yaml")])
    assert code == EXIT_OK
    out = capsys.readouterr().out
    assert "Generated quiz-demo" in out
    assert "Dry run for quiz-demo" in out
    assert (quiz_dir / "out/quiz-demo/manifest.json").is_file()
    assert (quiz_dir / "out/quiz-demo/report.md").is_file()
    assert (quiz_dir / "out/quiz-demo/upload-plan.md").is_file()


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
