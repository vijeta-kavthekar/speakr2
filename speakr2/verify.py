"""``speakr2 verify``: check every file in scope answers at its public address.

It asks each address for its headers only (an HTTP HEAD request), so nothing is
downloaded, and needs no storage keys: it checks what listeners will get.
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from speakr2 import __version__, paths
from speakr2.config import Config
from speakr2.generate import Entry, load_state, plan_files
from speakr2.manifest import ManifestRow, write_manifest
from speakr2.upload import CONTENT_TYPES, public_url

__all__ = ["Check", "VerifyResult", "verify"]


@dataclass
class Check:
    entry: Entry
    url: str
    ok: bool
    problem: str = ""


@dataclass
class VerifyResult:
    checks: list[Check] = field(default_factory=list)
    #: Files in scope that were never generated, so there is nothing to check.
    skipped: int = 0

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def summary(self) -> str:
        lines = []
        for lang in sorted({c.entry.lang for c in self.checks}):
            checks = [c for c in self.checks if c.entry.lang == lang]
            bad = [c for c in checks if not c.ok]
            lines.append(f"  {lang}: {len(checks) - len(bad)} of {len(checks)} answer correctly")
        failed = [c for c in self.checks if not c.ok]
        for check in failed[:20]:
            lines.append(f"  {check.url}: {check.problem}")
        if len(failed) > 20:
            lines.append(f"  ... and {len(failed) - 20} more")
        if self.skipped:
            lines.append(f"{self.skipped} file(s) in scope are not generated, so not checked.")
        return "\n".join(lines)


def _head(url: str, timeout: float) -> tuple[int, dict[str, str]]:
    request = urllib.request.Request(
        url, method="HEAD", headers={"User-Agent": f"speakr2/{__version__}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def _local_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _etag_md5(value: str) -> str:
    """Return a plain MD5 token from an HTTP ETag, or ``""`` if it is not one."""
    value = value.strip()
    if value.upper().startswith("W/"):
        value = value[2:].strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        value = value[1:-1]
    if len(value) == 32 and all(char in "0123456789abcdef" for char in value.lower()):
        return value.lower()
    return ""


def _is_md5(value: str) -> bool:
    return bool(_etag_md5(value))


def check_one(
    entry: Entry,
    url: str,
    size: int | None,
    local: Path | None,
    timeout: float = 20.0,
) -> Check:
    try:
        status, headers = _head(url, timeout)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return Check(entry, url, False, f"no answer ({reason})")
    if status != 200:
        return Check(entry, url, False, f"answered {status}")
    expected = CONTENT_TYPES.get("." + entry.path.rsplit(".", 1)[-1])
    content_type = headers.get("content-type", "").split(";")[0].strip()
    if expected and content_type != expected:
        return Check(entry, url, False, f"type is {content_type or 'missing'}, not {expected}")
    length = headers.get("content-length")
    if size is not None and length is not None and int(length) != size:
        return Check(entry, url, False, f"size is {length} bytes, not {size}: re-upload it")
    etag = headers.get("etag")
    etag_md5 = _etag_md5(etag or "")
    if etag_md5 and local is not None and local.is_file():
        expected_md5 = _local_md5(local)
        if etag_md5 != expected_md5:
            return Check(entry, url, False, "etag does not match the local file")
    return Check(entry, url, True)


def verify(
    config: Config,
    langs: Iterable[str] | None = None,
    where: dict[str, str] | None = None,
    workers: int = 16,
) -> VerifyResult:
    planned = plan_files(config, langs, where)
    state = load_state(paths.state_file(config))
    files = paths.files_dir(config)
    result = VerifyResult()
    todo: list[tuple[Entry, str, int | None, Path | None]] = []
    for entry, plan in planned.files:
        if plan is None:
            continue
        local = files / entry.path
        if entry.path not in state or not local.is_file():
            result.skipped += 1
            continue
        todo.append((entry, public_url(config, entry.path), local.stat().st_size, local))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        result.checks = list(pool.map(lambda job: check_one(*job), todo))
    _refresh_manifest_with_verify(config, result.checks)
    return result


def _refresh_manifest_with_verify(config: Config, checks: list[Check]) -> None:
    """Update the manifest's storage status from the verify results."""
    manifest_path = paths.project_dir(config) / "manifest.json"
    if not manifest_path.is_file():
        return
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    rows = [ManifestRow(**item) for item in data.get("files", [])]
    by_path = {row.path: row for row in rows}
    for check in checks:
        row = by_path.get(check.entry.path)
        if row is None:
            continue
        if check.ok:
            row.storage_status = "stored"
            row.storage_note = ""
        else:
            row.storage_status = "failed"
            row.storage_note = check.problem or "verification failed"
    write_manifest(
        config,
        rows,
        merge=True,
        scope=data.get("scope"),
        generated_at=data.get("generated_at"),
    )
