"""``speakr2 upload``: copy generated files to storage. A dry run unless told ``--yes``.

Each file in scope is compared with storage by content (the MD5 that S3 reports as an
object's ETag), so a file already stored is never uploaded again, whoever uploaded it.
Files are only ever added or replaced: Speakr2 never deletes from storage. Stored files
that no row points to any more are listed as orphans for a person to remove.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from speakr2 import paths, template
from speakr2.config import Config, StorageSpec
from speakr2.generate import Entry, load_state, missing_text, plan_files, save_state
from speakr2.jobs import jobs_for, say_columns
from speakr2.storage import Storage, StorageError
from speakr2.tables import load_tables

__all__ = [
    "CACHE_CONTROL",
    "CONTENT_TYPES",
    "Item",
    "UploadResult",
    "object_key",
    "public_url",
    "storage_spec",
    "upload",
]

Action = Literal[
    "upload", "replace", "unchanged", "not-generated", "out-of-date", "missing-text", "failed"
]

CONTENT_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg"}

#: Seven days. A changed file keeps its address, so a longer lifetime would keep serving the
#: old audio to listeners who already played it.
CACHE_CONTROL = "public, max-age=604800"


@dataclass
class Item:
    entry: Entry
    key: str
    action: Action
    error: str = ""


@dataclass
class UploadResult:
    items: list[Item] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    dry_run: bool = True
    uploaded: int = 0

    def of(self, *actions: Action) -> list[Item]:
        return [i for i in self.items if i.action in actions]

    @property
    def ok(self) -> bool:
        return not self.of("failed", "not-generated", "out-of-date")

    def summary(self) -> str:
        lines = []
        for lang in sorted({i.entry.lang for i in self.items}):
            counts = Counter(i.action for i in self.items if i.entry.lang == lang)
            size = sum(i.entry.size for i in self.items
                       if i.entry.lang == lang and i.action in ("upload", "replace"))  # fmt: skip
            words = _WORDS_DRY if self.dry_run else _WORDS_DONE
            parts = [f"{counts[a]} {words[a]}" for a in words if counts[a]]
            if size and self.dry_run:
                parts.append(f"{size / 1_000_000:.1f} MB to send")
            lines.append(f"  {lang}: {', '.join(parts) or 'nothing in scope'}")
        for item in self.of("not-generated", "out-of-date")[:10]:
            lines.append(f"  {item.action}: {item.entry.path}")
        if self.orphans:
            lines.append(
                f"{len(self.orphans)} stored file(s) no row uses any more (orphans; "
                "Speakr2 never deletes them):"
            )
            lines += [f"  {key}" for key in self.orphans[:20]]
            if len(self.orphans) > 20:
                lines.append(f"  ... and {len(self.orphans) - 20} more")
        return "\n".join(lines)


_WORDS_DRY: dict[Action, str] = {
    "upload": "to upload",
    "replace": "to replace",
    "unchanged": "already stored",
    "missing-text": "missing text",
    "not-generated": "not generated yet",
    "out-of-date": "out of date (run generate)",
}
_WORDS_DONE: dict[Action, str] = {
    "upload": "uploaded",
    "replace": "replaced",
    "unchanged": "already stored",
    "missing-text": "missing text",
    "not-generated": "not generated yet",
    "out-of-date": "out of date (run generate)",
    "failed": "failed",
}


def storage_spec(config: Config) -> StorageSpec:
    if config.storage is None:
        raise StorageError("the config has no storage section: add one to upload or verify")
    return config.storage


def object_key(config: Config, path: str) -> str:
    prefix = storage_spec(config).prefix.strip("/")
    return f"{prefix}/{path}" if prefix else path


def public_url(config: Config, path: str) -> str:
    from urllib.parse import quote

    return f"{storage_spec(config).public_base_url}/{quote(object_key(config, path))}"


def _md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def current_paths(config: Config) -> set[str]:
    """Every path a row in any language points to now: anything else stored is an orphan."""
    langs = list(config.languages)
    tables = load_tables(config, langs)
    found: set[str] = set()
    for name, recipe in config.recipes.items():
        spoken = say_columns(config, recipe)
        for job in jobs_for(config, name, tables[recipe.table], langs):
            if job.row.skip_reason or missing_text(config, job.lang, job.row, spoken):
                continue
            try:
                found.add(template.render(recipe.path, job.values()))
            except template.TemplateError:
                continue
    return found


def upload(
    config: Config,
    storage: Storage,
    langs: Iterable[str] | None = None,
    where: dict[str, str] | None = None,
    changed: bool = False,
    yes: bool = False,
    workers: int = 8,
) -> UploadResult:
    """Compare files in scope with storage; with ``yes``, upload the new and changed ones."""
    spec = storage_spec(config)
    planned = plan_files(config, langs, where)
    state_path = paths.state_file(config)
    state = load_state(state_path)
    files = paths.files_dir(config)
    prefix = spec.prefix.strip("/")
    stored = storage.list(f"{prefix}/" if prefix else "")
    result = UploadResult(dry_run=not yes)

    for entry, plan in planned.files:
        key = object_key(config, entry.path)
        if plan is None:
            result.items.append(Item(entry, key, "missing-text"))
            continue
        record = state.get(entry.path)
        local = files / entry.path
        if changed and record and record.get("uploaded") == entry.fingerprint:
            continue
        if not record or not local.is_file():
            action: Action = "not-generated"
        elif record.get("fingerprint") != entry.fingerprint:
            action = "out-of-date"
        else:
            entry.size = local.stat().st_size
            entry.duration = float(record.get("duration", 0.0))
            there = stored.get(key)
            if there is None:
                action = "upload"
            elif there.etag == _md5(local) and there.size == entry.size:
                action = "unchanged"
                record["uploaded"] = entry.fingerprint
            else:
                action = "replace"
        result.items.append(Item(entry, key, action))

    known = current_paths(config)
    result.orphans = sorted(
        key for key in stored if key.removeprefix(f"{prefix}/" if prefix else "") not in known
    )

    if yes:
        # Every file Speakr2 uploads today is audio. If a project ever uploads an index
        # file, it must go after this, so an app never sees an index pointing to missing audio.
        todo = result.of("upload", "replace")

        def send(item: Item) -> None:
            local = files / item.entry.path
            content_type = CONTENT_TYPES.get(local.suffix, "application/octet-stream")
            try:
                storage.put(item.key, local, content_type, CACHE_CONTROL, item.entry.fingerprint)
            except (StorageError, OSError) as exc:
                item.action = "failed"
                item.error = str(exc)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(send, todo))
        for item in todo:
            if item.action != "failed":
                state[item.entry.path]["uploaded"] = item.entry.fingerprint
                result.uploaded += 1
    save_state(state_path, state)
    return result
