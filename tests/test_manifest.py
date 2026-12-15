from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from speakr2.config import load_config
from speakr2.generate import Entry
from speakr2.manifest import (
    GENERATE_STATUSES,
    MANIFEST_FIELDS,
    STORAGE_STATUSES,
    build_rows,
    make_scope,
    write_manifest,
    write_report,
)
from speakr2.plan import write_upload_plan


def _entry(
    path: str,
    status: str,
    *,
    lang: str = "en",
    row_id: str = "q-101",
    variant: str | None = "think=3",
    groups: dict[str, str] | None = None,
    fingerprint: str = "fp1",
    size: int = 1200,
    duration: float = 1.5,
    error: str = "",
) -> Entry:
    return Entry(
        path,
        "question",
        "items",
        row_id,
        lang,
        variant,
        groups or {"Topic": "Animals", "Level": "1"},
        status,
        fingerprint,
        size,
        duration,
        error=error,
    )


def _sample_rows():
    config = load_config(Path("tests/fixtures/quiz.yaml"))
    entries = [
        _entry("audio/en/animals/l1/q-101-t3.mp3", "new"),
        _entry(
            "audio/en/animals/l1/q-101-t5.mp3",
            "unchanged",
            variant="think=5",
            fingerprint="fp2",
        ),
        _entry("audio/hi/animals/l1/q-101-t3.mp3", "changed", lang="hi", fingerprint="fp3"),
        _entry(
            "audio/es/plants/l2/q-104-t8.mp3",
            "missing-text",
            lang="es",
            row_id="q-104",
            variant="think=8",
            groups={"Topic": "Plants", "Level": "2"},
            fingerprint="",
            size=0,
            duration=0.0,
        ),
    ]
    rows = build_rows(
        config,
        entries,
        uploaded_paths={"audio/en/animals/l1/q-101-t5.mp3"},
        orphans=["audio/en/old/q-000-t3.mp3"],
    )
    return config, rows


def test_manifest_contract_fields_and_statuses() -> None:
    _config, rows = _sample_rows()
    # Public contract: fields and allowed status values.
    assert MANIFEST_FIELDS == [
        "id",
        "lang",
        "recipe",
        "variant",
        "path",
        "public_url",
        "size",
        "duration",
        "fingerprint",
        "generate_status",
        "storage_status",
        "storage_note",
        "groups",
    ]
    assert GENERATE_STATUSES == ["new", "changed", "unchanged", "missing-text", "orphan"]
    assert STORAGE_STATUSES == ["stored", "pending", "failed", "not-checked"]
    assert {r.generate_status for r in rows} <= set(GENERATE_STATUSES)
    assert {r.storage_status for r in rows} <= set(STORAGE_STATUSES)
    assert {k for row in rows for k in row.as_dict()} == set(MANIFEST_FIELDS)


def test_every_generate_and_storage_case(tmp_path: Path) -> None:
    """One row per status case, so the docs examples stay honest."""
    config = load_config(Path("tests/fixtures/quiz.yaml"))
    entries = [
        _entry("audio/en/a.mp3", "new", fingerprint="new"),
        _entry("audio/en/b.mp3", "changed", fingerprint="changed"),
        _entry("audio/en/c.mp3", "unchanged", fingerprint="unchanged"),
        _entry("audio/en/d.mp3", "missing-text", fingerprint=""),
        _entry("audio/en/e.mp3", "failed", fingerprint="failed", error="ffmpeg failed"),
    ]
    rows = build_rows(
        config,
        entries,
        actions={
            # A real upload run: upload, replace, unchanged, failed and not-generated.
            "audio/en/a.mp3": "upload",
            "audio/en/b.mp3": "replace",
            "audio/en/c.mp3": "unchanged",
            "audio/en/d.mp3": "failed",
            "audio/en/e.mp3": "not-generated",
        },
        notes={"audio/en/d.mp3": "text disappeared", "audio/en/e.mp3": "generation failed"},
        uploaded_paths={"audio/en/a.mp3", "audio/en/b.mp3"},
        orphans=["audio/en/old.mp3"],
    )
    by_path = {row.path: row for row in rows}

    assert by_path["audio/en/a.mp3"].generate_status == "new"
    assert by_path["audio/en/a.mp3"].storage_status == "stored"
    assert by_path["audio/en/b.mp3"].generate_status == "changed"
    assert by_path["audio/en/b.mp3"].storage_status == "stored"
    assert by_path["audio/en/c.mp3"].generate_status == "unchanged"
    assert by_path["audio/en/c.mp3"].storage_status == "stored"
    assert by_path["audio/en/d.mp3"].generate_status == "missing-text"
    assert by_path["audio/en/d.mp3"].storage_status == "failed"
    assert by_path["audio/en/d.mp3"].storage_note == "text disappeared"
    assert by_path["audio/en/e.mp3"].storage_status == "failed"
    assert by_path["audio/en/e.mp3"].storage_note == "generation failed"
    assert by_path["audio/en/old.mp3"].generate_status == "orphan"
    assert by_path["audio/en/old.mp3"].storage_status == "stored"


def test_dry_run_upload_is_pending(tmp_path: Path) -> None:
    config = load_config(Path("tests/fixtures/quiz.yaml"))
    entries = [_entry("audio/en/a.mp3", "new")]
    rows = build_rows(
        config,
        entries,
        actions={"audio/en/a.mp3": "upload"},
        uploaded_paths=set(),
    )
    assert rows[0].generate_status == "new"
    assert rows[0].storage_status == "pending"


def test_failed_generation_keeps_last_generate_status() -> None:
    config = load_config(Path("tests/fixtures/quiz.yaml"))
    entry = _entry("audio/en/a.mp3", "failed", fingerprint="fp1", error="ffmpeg failed")
    rows = build_rows(
        config,
        [entry],
        state={"audio/en/a.mp3": {"fingerprint": "fp1", "uploaded": "fp1"}},
    )
    assert rows[0].generate_status == "unchanged"
    assert rows[0].storage_status == "failed"
    assert rows[0].storage_note == "ffmpeg failed"


def test_write_manifest_json_and_csv(tmp_path: Path) -> None:
    config, rows = _sample_rows()
    scope = make_scope("generate", ["en", "hi", "es"], {}, filtered=False)
    json_path, csv_path = write_manifest(
        config, rows, out_dir=tmp_path, scope=scope, generated_at="2026-01-02T03:04:05Z"
    )
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["project"] == "quiz-demo"
    assert data["generated_at"] == "2026-01-02T03:04:05Z"
    assert data["scope"] == {
        "command": "generate",
        "languages": ["en", "hi", "es"],
        "where": {},
        "filtered": False,
    }
    assert list(data["files"][0].keys()) == MANIFEST_FIELDS
    assert (
        data["files"][0]["public_url"]
        == "https://audio.example.com/audio/en/animals/l1/q-101-t3.mp3"
    )
    assert data["files"][-1]["path"] == "audio/hi/animals/l1/q-101-t3.mp3"
    by_path = {item["path"]: item for item in data["files"]}
    assert by_path["audio/en/old/q-000-t3.mp3"]["generate_status"] == "orphan"

    with csv_path.open(encoding="utf-8", newline="") as f:
        read = list(csv.DictReader(f))
    assert list(read[0].keys()) == MANIFEST_FIELDS
    assert json.loads(read[0]["groups"]) == {"Level": "1", "Topic": "Animals"}


def test_filtered_run_merges_with_previous_manifest(tmp_path: Path) -> None:
    config, rows = _sample_rows()
    write_manifest(config, rows, out_dir=tmp_path)

    # A later --lang en run only sees English rows.
    en_rows = [r for r in rows if r.lang == "en" and r.generate_status != "orphan"]
    en_rows[0].size = 9999
    scope = make_scope("generate", ["en"], {}, filtered=True)
    json_path, _csv_path = write_manifest(
        config, en_rows, out_dir=tmp_path, scope=scope, merge=True
    )
    data = json.loads(json_path.read_text(encoding="utf-8"))
    by_path = {item["path"]: item for item in data["files"]}

    # The filtered run's row is updated, everything else survives untouched.
    assert by_path["audio/en/animals/l1/q-101-t3.mp3"]["size"] == 9999
    assert "audio/hi/animals/l1/q-101-t3.mp3" in by_path
    assert "audio/es/plants/l2/q-104-t8.mp3" in by_path
    assert "audio/en/old/q-000-t3.mp3" in by_path
    assert data["scope"]["filtered"] is True
    assert data["scope"]["languages"] == ["en"]


def test_write_report_and_upload_plan(tmp_path: Path) -> None:
    config, rows = _sample_rows()
    report = write_report(config, rows, title="test report", out_dir=tmp_path)
    plan = write_upload_plan(config, rows, config_path="quiz.yaml", out_dir=tmp_path)
    report_text = report.read_text(encoding="utf-8")
    plan_text = plan.read_text(encoding="utf-8")

    assert "# quiz-demo test report" in report_text
    assert "## Totals by language" in report_text
    assert "## Files by group" in report_text
    assert "## What changed this run" in report_text

    assert "# quiz-demo upload plan" in plan_text
    assert "speakr2 upload -c quiz.yaml --lang en --where Topic=Animals Level=1 --yes" in plan_text
    assert "speakr2 upload -c quiz.yaml --lang hi --yes" in plan_text
    assert "speakr2 upload -c quiz.yaml --changed --yes" in plan_text
    assert "speakr2 upload -c quiz.yaml --yes" in plan_text
    assert "upload\\en\\animals\\l1.ps1" in plan_text
    assert "out/quiz-demo/upload/en/animals/l1.sh" in plan_text
    assert (
        "All commands and paths in this plan are relative to the project folder "
        "(the folder that contains the config)."
    ) in plan_text

    # per-block scripts exist in both forms
    ps1 = tmp_path / "upload/en/animals/l1.ps1"
    sh = tmp_path / "upload/en/animals/l1.sh"
    assert ps1.exists()
    assert sh.exists()
    ps1_text = ps1.read_text(encoding="utf-8")
    sh_text = sh.read_text(encoding="utf-8")
    assert "wrangler r2 object put" in ps1_text
    assert "https://audio.example.com" not in ps1_text  # uses bucket/key, not public URL
    assert "my-audio-bucket/audio/en/animals/l1/q-101-t3.mp3" in ps1_text
    assert "--cache-control" in ps1_text
    assert "public, max-age=86400" in ps1_text
    assert "wrangler r2 object put" in sh_text
    assert "my-audio-bucket/audio/en/animals/l1/q-101-t3.mp3" in sh_text
    assert "SCRIPT_DIR=$(CDPATH=" in sh_text
    assert "Upload failed:" in sh_text
    assert "exit 1" in sh_text
    assert "$SCRIPT_DIR = Split-Path -Parent $MyInvocation.MyCommand.Path" in ps1_text
    assert "Upload failed:" in ps1_text
    assert "$LASTEXITCODE -ne 0" in ps1_text
    assert "exit $LASTEXITCODE" in ps1_text


@pytest.mark.skipif(shutil.which("sh") is None, reason="POSIX sh is not installed")
def test_hand_upload_shell_uses_script_location_and_stops_on_failure(tmp_path: Path) -> None:
    config, rows = _sample_rows()
    plan = write_upload_plan(config, rows, config_path="quiz.yaml", out_dir=tmp_path)
    assert plan.is_file()

    sh = tmp_path / "upload/en/animals/l1.sh"
    for row in ("q-101-t3.mp3", "q-101-t5.mp3"):
        local = tmp_path / "files/audio/en/animals/l1" / row
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"audio")

    bin_dir = tmp_path.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    wrangler = bin_dir / "wrangler"
    wrangler.write_text("#!/usr/bin/env sh\nexit 7\n", encoding="utf-8")
    wrangler.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    result = subprocess.run(
        ["sh", str(sh)],
        cwd=tmp_path.parent,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "Upload failed:" in result.stderr
    assert "q-101-t3.mp3" in result.stderr
