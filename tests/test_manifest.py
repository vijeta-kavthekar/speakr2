from __future__ import annotations

import csv
import json
from pathlib import Path

from speakr2.config import load_config
from speakr2.generate import Entry
from speakr2.manifest import MANIFEST_FIELDS, STATUSES, build_rows, write_manifest, write_report
from speakr2.plan import write_upload_plan


def _sample_rows():
    config = load_config(Path("tests/fixtures/quiz.yaml"))
    entries = [
        Entry(
            "audio/en/animals/l1/q-101-t3.mp3",
            "question",
            "items",
            "q-101",
            "en",
            "think=3",
            {"Topic": "Animals", "Level": "1"},
            "new",
            "fp1",
            1200,
            1.5,
        ),
        Entry(
            "audio/en/animals/l1/q-101-t5.mp3",
            "question",
            "items",
            "q-101",
            "en",
            "think=5",
            {"Topic": "Animals", "Level": "1"},
            "unchanged",
            "fp2",
            1300,
            3.5,
        ),
        Entry(
            "audio/hi/animals/l1/q-101-t3.mp3",
            "question",
            "items",
            "q-101",
            "hi",
            "think=3",
            {"Topic": "Animals", "Level": "1"},
            "changed",
            "fp3",
            1400,
            1.6,
        ),
        Entry(
            "audio/es/plants/l2/q-104-t8.mp3",
            "question",
            "items",
            "q-104",
            "es",
            "think=8",
            {"Topic": "Plants", "Level": "2"},
            "missing-text",
            "",
            0,
            0.0,
        ),
    ]
    rows = build_rows(
        config,
        entries,
        uploaded_paths={"audio/en/animals/l1/q-101-t5.mp3"},
        orphans=["audio/en/old/q-000-t3.mp3"],
    )
    return config, rows


def test_manifest_contract_fields_and_statuses(tmp_path: Path) -> None:
    _config, rows = _sample_rows()
    # Public contract: fields and allowed statuses.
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
        "status",
        "groups",
    ]
    assert STATUSES == [
        "new",
        "changed",
        "unchanged",
        "uploaded",
        "failed",
        "missing-text",
        "orphan",
    ]
    assert {r.status for r in rows} <= set(STATUSES)
    assert {k for row in rows for k in row.as_dict()} == set(MANIFEST_FIELDS)


def test_write_manifest_json_and_csv(tmp_path: Path) -> None:
    config, rows = _sample_rows()
    json_path, csv_path = write_manifest(config, rows, out_dir=tmp_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["project"] == "quiz-demo"
    assert list(data["files"][0].keys()) == MANIFEST_FIELDS
    assert (
        data["files"][0]["public_url"]
        == "https://audio.example.com/audio/en/animals/l1/q-101-t3.mp3"
    )
    assert data["files"][-1]["status"] == "orphan"

    with csv_path.open(encoding="utf-8", newline="") as f:
        read = list(csv.DictReader(f))
    assert list(read[0].keys()) == MANIFEST_FIELDS
    assert json.loads(read[0]["groups"]) == {"Level": "1", "Topic": "Animals"}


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
