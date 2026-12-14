"""``speakr2 verify``: check every file in scope answers at its public address.

It asks each address for its headers only (an HTTP HEAD request), so nothing is
downloaded, and needs no storage keys: it checks what listeners will get.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from speakr2 import __version__, paths
from speakr2.config import Config
from speakr2.generate import Entry, load_state, plan_files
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


def check_one(entry: Entry, url: str, size: int | None, timeout: float = 20.0) -> Check:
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
    todo: list[tuple[Entry, str, int | None]] = []
    for entry, plan in planned.files:
        if plan is None:
            continue
        local = files / entry.path
        if entry.path not in state or not local.is_file():
            result.skipped += 1
            continue
        todo.append((entry, public_url(config, entry.path), local.stat().st_size))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        result.checks = list(pool.map(lambda job: check_one(*job), todo))
    return result
