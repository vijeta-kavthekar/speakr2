from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import boto3
import pytest
from moto import mock_aws

import speakr2.engines as engines
from speakr2 import paths
from speakr2.config import Config
from speakr2.generate import generate, load_state
from speakr2.manifest import build_rows, write_manifest
from speakr2.storage import Storage, StorageError, Stored
from speakr2.storage.s3 import S3Storage, load_env_file, redact
from speakr2.upload import UploadResult, upload
from speakr2.verify import check_one, verify
from tests.conftest import Rows
from tests.tables_data import QUIZ_HEADER

pytestmark = pytest.mark.skipif(
    not (os.environ.get("SPEAKR2_FFMPEG") or shutil.which("ffmpeg")), reason="ffmpeg not installed"
)

BUCKET = "my-audio-bucket"
# Invented values, distinctive enough to search every output for.
KEY_ID = "SPK2KEYIDexample0001"
SECRET = "sp2-invented-secret-must-never-appear-7f3a9c"
ENDPOINT = "https://s3.us-east-1.amazonaws.com"
ENV = {"SPEAKR2_S3_ENDPOINT": ENDPOINT, "SPEAKR2_S3_KEY_ID": KEY_ID, "SPEAKR2_S3_SECRET": SECRET}


@pytest.fixture(autouse=True)
def fresh_engines() -> Iterator[None]:
    engines._made.clear()
    yield
    engines._made.clear()


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A fake S3 with the bucket in it, and the storage settings in the environment."""
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    with mock_aws():
        client = boto3.client(
            "s3",
            region_name="us-east-1",
            aws_access_key_id=KEY_ID,
            aws_secret_access_key=SECRET,
        )
        client.create_bucket(Bucket=BUCKET)
        yield client


def stored_keys(client: Any) -> list[str]:
    page = client.list_objects_v2(Bucket=BUCKET)
    return sorted(item["Key"] for item in page.get("Contents", []))


def actions(result: UploadResult, lang: str | None = None) -> dict[str, int]:
    found: dict[str, int] = {}
    for item in result.items:
        if lang in (None, item.entry.lang):
            found[item.action] = found.get(item.action, 0) + 1
    return found


def col(name: str) -> int:
    return QUIZ_HEADER.index(name)


def edit_hindi_answer(rows: Rows) -> None:
    rows[2][col("Answer (hi)")] = "आठ पैर"


# ---------------------------------------------------------------- upload


def test_dry_run_changes_nothing(quiz: Callable[..., Config], s3: Any) -> None:
    """Acceptance: upload without --yes changes nothing in storage."""
    config = quiz()
    generate(config)
    result = upload(config, S3Storage(BUCKET))
    assert result.dry_run
    assert actions(result) == {"upload": 36}
    assert stored_keys(s3) == []


def test_upload_then_nothing_to_do(quiz: Callable[..., Config], s3: Any) -> None:
    """Acceptance: running again with nothing changed uploads 0 files."""
    config = quiz()
    generate(config)
    first = upload(config, S3Storage(BUCKET), yes=True)
    assert first.uploaded == 36
    assert len(stored_keys(s3)) == 36
    assert "audio/hi/animals/l1/q-101-t3.mp3" in stored_keys(s3)

    generate(quiz())
    again = upload(quiz(), S3Storage(BUCKET), yes=True)
    assert actions(again) == {"unchanged": 36}
    assert again.uploaded == 0


def test_one_hindi_answer_uploads_three(quiz: Callable[..., Config], s3: Any) -> None:
    """Acceptance: editing one Hindi answer uploads only that item's Hindi files."""
    generate(quiz())
    upload(quiz(), S3Storage(BUCKET), yes=True)
    config = quiz(edit_hindi_answer)
    generate(config)
    result = upload(config, S3Storage(BUCKET), yes=True)
    assert sorted(i.key for i in result.of("replace")) == [
        f"audio/hi/animals/l2/q-103-t{t}.mp3" for t in (3, 5, 8)
    ]
    assert actions(result) == {"replace": 3, "unchanged": 33}


def test_one_level_in_one_language(quiz: Callable[..., Config], s3: Any) -> None:
    """Acceptance: uploading one level in one language touches only that block's files."""
    config = quiz()
    generate(config)
    result = upload(config, S3Storage(BUCKET), ["hi"], {"Topic": "Animals", "Level": "1"}, yes=True)
    expected = [f"audio/hi/animals/l1/q-10{n}-t{t}.mp3" for n in (1, 2) for t in (3, 5, 8)]
    assert stored_keys(s3) == expected
    assert result.uploaded == 6


def test_headers(quiz: Callable[..., Config], s3: Any) -> None:
    config = quiz()
    generate(config)
    upload(config, S3Storage(BUCKET), ["es"], yes=True)
    head = s3.head_object(Bucket=BUCKET, Key="audio/es/plants/l1/q-104-t3.mp3")
    assert head["ContentType"] == "audio/mpeg"
    assert head["CacheControl"] == "public, max-age=86400"
    state = load_state(paths.state_file(config))
    fingerprint = state["audio/es/plants/l1/q-104-t3.mp3"]["fingerprint"]
    assert head["Metadata"] == {"speakr2-fingerprint": fingerprint}


def test_cache_control_setting(quiz: Callable[..., Config], s3: Any) -> None:
    config = quiz(change_config=lambda d: d["storage"].update(cache_control="no-cache"))
    generate(config, ["hi"])
    upload(config, S3Storage(BUCKET), ["hi"], yes=True)
    head = s3.head_object(Bucket=BUCKET, Key="audio/hi/plants/l1/q-104-t3.mp3")
    assert head["CacheControl"] == "no-cache"


def test_prefix(quiz: Callable[..., Config], s3: Any) -> None:
    config = quiz(change_config=lambda d: d["storage"].update(prefix="/quiz-demo/"))
    generate(config)
    upload(config, S3Storage(BUCKET), ["en"], yes=True)
    assert stored_keys(s3)[0] == "quiz-demo/audio/en/animals/l1/q-101-t3.mp3"
    assert actions(upload(config, S3Storage(BUCKET), ["en"])) == {"unchanged": 12}


def test_orphans_are_listed_never_deleted(quiz: Callable[..., Config], s3: Any) -> None:
    config = quiz()
    generate(config)
    upload(config, S3Storage(BUCKET), ["es"], yes=True)
    s3.put_object(Bucket=BUCKET, Key="audio/es/old/q-001-t3.mp3", Body=b"old")

    def drop_spanish(rows: Rows) -> None:
        for name in ("Question (es)", "Answer (es)", "Fact (es)"):
            rows[0][col(name)] = None

    result = upload(quiz(drop_spanish), S3Storage(BUCKET), ["es"], yes=True)
    assert result.orphans == [
        "audio/es/animals/l1/q-101-t3.mp3",
        "audio/es/animals/l1/q-101-t5.mp3",
        "audio/es/animals/l1/q-101-t8.mp3",
        "audio/es/old/q-001-t3.mp3",
    ]
    assert actions(result) == {"missing-text": 3, "unchanged": 9}
    assert len(stored_keys(s3)) == 13
    assert "orphans; Speakr2 never deletes them" in result.summary()


def test_files_not_ready_are_never_uploaded(quiz: Callable[..., Config], s3: Any) -> None:
    config = quiz()
    generate(config, ["hi"])
    (paths.files_dir(config) / "audio/hi/plants/l1/q-104-t8.mp3").unlink()
    result = upload(quiz(edit_hindi_answer), S3Storage(BUCKET), ["hi", "es"], yes=True)
    assert actions(result, "es") == {"not-generated": 12}
    assert actions(result, "hi") == {"upload": 8, "out-of-date": 3, "not-generated": 1}
    assert not result.ok
    assert len(stored_keys(s3)) == 8


def test_changed_only(quiz: Callable[..., Config], s3: Any) -> None:
    generate(quiz())
    upload(quiz(), S3Storage(BUCKET), yes=True)
    config = quiz(edit_hindi_answer)
    generate(config)
    result = upload(config, S3Storage(BUCKET), changed=True)
    assert actions(result) == {"replace": 3}


class BrokenStorage(Storage):
    def __init__(self) -> None:
        self.objects: dict[str, Stored] = {}

    def list(self, prefix: str) -> dict[str, Stored]:
        return dict(self.objects)

    def put(self, key: str, path: Path, content_type: str, cache: str, fingerprint: str) -> None:
        if "/es/" in key:
            raise StorageError(f"could not upload {key}: slow down")
        self.objects[key] = Stored("x", 1)


def test_a_failed_upload_is_retried_next_time(quiz: Callable[..., Config]) -> None:
    config = quiz()
    generate(config)
    storage = BrokenStorage()
    result = upload(config, storage, yes=True)
    assert result.uploaded == 24
    assert len(result.of("failed")) == 12
    assert not result.ok
    state = load_state(paths.state_file(config))
    assert "uploaded" not in state["audio/es/plants/l1/q-104-t3.mp3"]
    assert "uploaded" in state["audio/hi/plants/l1/q-104-t3.mp3"]


# ---------------------------------------------------------------- keys


def test_missing_keys_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPEAKR2_S3_SECRET", raising=False)
    monkeypatch.setenv("SPEAKR2_S3_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("SPEAKR2_S3_KEY_ID", KEY_ID)
    with pytest.raises(StorageError, match="set SPEAKR2_S3_SECRET as environment variables"):
        S3Storage(BUCKET)


def test_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SPEAKR2_S3_ENDPOINT", "https://already.example.com")
    (tmp_path / ".env").write_text(
        "# storage\nexport SPEAKR2_S3_KEY_ID='abc123'\nSPEAKR2_S3_SECRET = \"s=e=c\"\n"
        "SPEAKR2_S3_ENDPOINT=https://from-file.example.com\nOTHER_TOOL=1\n",
        encoding="utf-8",
    )
    assert load_env_file(tmp_path, tmp_path) == [tmp_path / ".env"]
    assert os.environ["SPEAKR2_S3_KEY_ID"] == "abc123"
    assert os.environ["SPEAKR2_S3_SECRET"] == "s=e=c"
    assert os.environ["SPEAKR2_S3_ENDPOINT"] == "https://already.example.com"
    assert "OTHER_TOOL" not in os.environ


def test_redact() -> None:
    text = f"denied for {KEY_ID} at {ENDPOINT}/x using {SECRET}"
    assert redact(text, ENV) == (
        "denied for <SPEAKR2_S3_KEY_ID> at <SPEAKR2_S3_ENDPOINT>/x using <SPEAKR2_S3_SECRET>"
    )


def leaks(text: str) -> list[str]:
    secret_values = (KEY_ID, SECRET, "acct-0f1e2d3c4b5a")
    return [value for value in secret_values if value in text]


def test_keys_never_leak(
    quiz: Callable[..., Config],
    s3: Any,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security: no key appears in any output or any file a run writes."""
    from speakr2.cli import main

    config = quiz()
    path = str(config.base_dir / "quiz.yaml")
    for argv in (["validate"], ["generate"], ["upload"], ["upload", "--yes"], ["upload"]):
        main([argv[0], "-c", path, *argv[1:]])
    # A storage error, which quotes the endpoint it could not reach.
    monkeypatch.setenv("SPEAKR2_S3_ENDPOINT", "https://acct-0f1e2d3c4b5a.r2.invalid")
    monkeypatch.setattr("botocore.config.Config.__init__", _no_retries(), raising=True)
    assert main(["upload", "-c", path]) == 1

    out = capsys.readouterr()
    assert "<SPEAKR2_S3_ENDPOINT>" in out.err
    assert leaks(out.out + out.err) == []
    for written in paths.project_dir(config).rglob("*"):
        if written.is_file() and written.suffix in (".json", ".md", ".csv", ".txt"):
            assert leaks(written.read_text(encoding="utf-8")) == [], written


def _no_retries() -> Any:
    from botocore.config import Config as BotoConfig

    original = BotoConfig.__init__

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        kwargs["retries"] = {"max_attempts": 1, "mode": "standard"}
        kwargs.setdefault("connect_timeout", 2)
        original(self, *args, **kwargs)

    return init


def test_no_keys_in_the_repository() -> None:
    """Security: nothing tracked by git looks like a storage key or a filled-in .env file."""
    root = Path(__file__).parent.parent
    try:
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    assert [f for f in tracked if re.search(r"(^|/)\.env(\.|$)", f)] == [".env.example"]
    filled = re.compile(r"SPEAKR2_S3_(KEY_ID|SECRET)\s*[=:]\s*['\"]?[A-Za-z0-9/+]{16,}")
    aws_key = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
    for name in tracked:
        if name == "tests/test_upload.py" or not (root / name).is_file():
            continue
        try:
            text = (root / name).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        assert not filled.search(text), name
        assert not aws_key.search(text), name


# ---------------------------------------------------------------- verify


@pytest.fixture
def public_site(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    """A local web server standing in for the storage's public address."""
    root = tmp_path / "public"
    root.mkdir()
    handler = functools.partial(QuietHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", root
    server.shutdown()
    server.server_close()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map: ClassVar[dict[str, str]] = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".mp3": "audio/mpeg",
    }

    def log_message(self, format: str, *args: Any) -> None:
        pass


def test_verify(quiz: Callable[..., Config], public_site: tuple[str, Path]) -> None:
    url, root = public_site
    config = quiz(change_config=lambda d: d["storage"].update(public_base_url=url))
    gen = generate(config, ["hi"])
    rows = build_rows(config, gen.entries)
    write_manifest(config, rows)
    shutil.copytree(paths.files_dir(config), root, dirs_exist_ok=True)
    result = verify(config, ["hi"])
    assert result.ok
    assert len(result.checks) == 12

    manifest_path = paths.project_dir(config) / "manifest.json"
    assert manifest_path.is_file()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_path = {item["path"]: item for item in data["files"]}
    for path, item in by_path.items():
        if item["lang"] == "hi":
            assert item["storage_status"] == "stored", path
            assert item["storage_note"] == "", path

    (root / "audio/hi/animals/l1/q-101-t3.mp3").unlink()
    (root / "audio/hi/animals/l1/q-101-t5.mp3").write_bytes(b"short")
    result = verify(config, ["hi", "es"], {"Topic": "Animals", "Level": "1"})
    problems = {c.url.rsplit("/", 1)[-1]: c.problem for c in result.checks if not c.ok}
    assert problems == {
        "q-101-t3.mp3": "answered 404",
        "q-101-t5.mp3": problems["q-101-t5.mp3"],
    }
    assert problems["q-101-t5.mp3"].startswith("size is 5 bytes, not ")
    assert result.skipped == 6
    assert "hi: 4 of 6 answer correctly" in result.summary()

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_path = {item["path"]: item for item in data["files"]}
    assert by_path["audio/hi/animals/l1/q-101-t3.mp3"]["storage_status"] == "failed"
    assert by_path["audio/hi/animals/l1/q-101-t3.mp3"]["storage_note"] == "answered 404"
    assert by_path["audio/hi/animals/l1/q-101-t5.mp3"]["storage_status"] == "failed"
    assert by_path["audio/hi/animals/l1/q-101-t5.mp3"]["storage_note"].startswith(
        "size is 5 bytes, not "
    )


def test_verify_unreachable(quiz: Callable[..., Config]) -> None:
    config = quiz(change_config=lambda d: d["storage"].update(public_base_url="http://127.0.0.1:9"))
    generate(config, ["es"], {"Topic": "Plants"})
    result = verify(config, ["es"], {"Topic": "Plants"})
    assert not result.ok
    assert all(c.problem.startswith("no answer") for c in result.checks)


def test_check_one_matches_plain_md5_etag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "a.mp3"
    path.write_bytes(b"hello")
    etag = hashlib.md5(path.read_bytes()).hexdigest()
    monkeypatch.setattr(
        "speakr2.verify._head",
        lambda url, timeout: (
            200,
            {"content-type": "audio/mpeg", "etag": f'"{etag}"'},
        ),
    )
    entry = SimpleNamespace(path="audio/en/a.mp3")
    check = check_one(entry, "http://example", size=path.stat().st_size, local=path)
    assert check.ok

    monkeypatch.setattr(
        "speakr2.verify._head",
        lambda url, timeout: (
            200,
            {"content-type": "audio/mpeg", "etag": f'W/"{etag}"'},
        ),
    )
    check = check_one(entry, "http://example", size=path.stat().st_size, local=path)
    assert check.ok

    wrong = "0" * 32
    monkeypatch.setattr(
        "speakr2.verify._head",
        lambda url, timeout: (200, {"content-type": "audio/mpeg", "etag": wrong}),
    )
    check = check_one(entry, "http://example", size=path.stat().st_size, local=path)
    assert not check.ok
    assert check.problem == "etag does not match the local file"
