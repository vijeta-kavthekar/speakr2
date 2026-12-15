"""Manifest and human report for a run.

``manifest.json`` is a public contract for other projects: its fields and status
values are documented in docs/manifest.md and covered by tests. ``manifest.csv``
holds the same rows for spreadsheets. ``report.md`` is the human summary.

A run's manifest records two separate facts per file:

* ``generate_status``: what this run did to the file (new, changed, unchanged,
  missing-text, orphan).
* ``storage_status``: where the file stands in storage after this run (stored,
  pending, failed, not-checked), with the reason for a failure in
  ``storage_note``.

A filtered run (``--lang`` or ``--where``) merges into the previous manifest, so
files outside the filter keep their last known entry. The top-level
``generated_at`` and ``scope`` say when the run happened and what it covered.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from speakr2 import __version__, paths
from speakr2.config import Config
from speakr2.generate import Entry, load_state
from speakr2.upload import public_url

__all__ = [
    "GENERATE_STATUSES",
    "MANIFEST_FIELDS",
    "STORAGE_STATUSES",
    "ManifestRow",
    "build_rows",
    "make_scope",
    "write_manifest",
    "write_report",
]

MANIFEST_FIELDS = [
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

GENERATE_STATUSES = ["new", "changed", "unchanged", "missing-text", "orphan"]
STORAGE_STATUSES = ["stored", "pending", "failed", "not-checked"]


@dataclass
class ManifestRow:
    id: str
    lang: str
    recipe: str
    variant: str | None
    path: str
    public_url: str
    size: int
    duration: float
    fingerprint: str
    generate_status: str
    storage_status: str
    storage_note: str = ""
    groups: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_scope(
    command: str,
    languages: list[str],
    where: Mapping[str, str] | None = None,
    *,
    filtered: bool,
) -> dict[str, Any]:
    """What a run covered, for the manifest's top-level ``scope``."""
    return {
        "command": command,
        "languages": list(languages),
        "where": dict(where or {}),
        "filtered": filtered,
    }


def _url(config: Config, path: str) -> str:
    if config.storage is None or not path:
        return ""
    return public_url(config, path)


def _stored(record: Mapping[str, Any], fingerprint: str) -> bool:
    """Whether the state says this exact content was uploaded before."""
    uploaded = str(record.get("uploaded", ""))
    return bool(fingerprint) and uploaded == fingerprint


def _generate_status(entry: Entry, record: Mapping[str, Any]) -> str:
    """What the last generate did to this file; ``new`` when never generated."""
    if entry.status == "missing-text":
        return "missing-text"
    if entry.status in ("new", "changed", "unchanged"):
        return entry.status
    if entry.status == "preview":
        return "new"
    # A failed generation: keep the last known generate status. Older state files
    # have no status, so infer it from the fingerprint.
    previous = str(record.get("status", ""))
    if previous in ("new", "changed", "unchanged"):
        return previous
    if not record:
        return "new"
    old = str(record.get("fingerprint", ""))
    return "unchanged" if entry.fingerprint and old == entry.fingerprint else "changed"


def _row_from_entry(
    config: Config,
    entry: Entry,
    record: Mapping[str, Any],
    *,
    action: str | None,
    note: str,
    uploaded: bool,
) -> ManifestRow:
    fingerprint = entry.fingerprint or str(record.get("fingerprint", ""))
    generate_status = _generate_status(entry, record)
    storage_status = "not-checked"
    storage_note = ""

    if action is None:
        # A generate run. It never talks to storage; state tells what was stored before.
        if entry.status == "failed":
            storage_status, storage_note = "failed", entry.error or "generation failed"
        elif entry.status == "missing-text":
            storage_status = "not-checked"
        elif _stored(record, fingerprint):
            storage_status = "stored"
    else:
        # An upload run (real or dry run).
        if action in ("upload", "replace"):
            storage_status = "stored" if uploaded else "pending"
        elif action == "unchanged":
            storage_status = "stored"
        elif action == "missing-text":
            storage_status = "not-checked"
        else:  # failed, not-generated, out-of-date
            storage_status = "failed"
            storage_note = note or "upload failed"

    return ManifestRow(
        id=entry.row_id,
        lang=entry.lang,
        recipe=entry.recipe,
        variant=entry.variant,
        path=entry.path,
        public_url=_url(config, entry.path),
        size=entry.size or int(record.get("size", 0)),
        duration=entry.duration or float(record.get("duration", 0.0)),
        fingerprint=fingerprint,
        generate_status=generate_status,
        storage_status=storage_status,
        storage_note=storage_note,
        groups=dict(entry.groups),
    )


def build_rows(
    config: Config,
    entries: list[Entry],
    *,
    actions: Mapping[str, str] | None = None,
    notes: Mapping[str, str] | None = None,
    uploaded_paths: set[str] | None = None,
    state: dict[str, dict[str, Any]] | None = None,
    orphans: list[str] | None = None,
) -> list[ManifestRow]:
    """Build manifest rows for this run.

    ``actions`` maps a path to its upload action (upload, replace, unchanged, ...)
    when the run checked storage; ``notes`` holds the reason for a failure.
    """
    state = load_state(paths.state_file(config)) if state is None else state
    uploaded_paths = uploaded_paths or set()
    notes = notes or {}
    rows: list[ManifestRow] = []
    for entry in entries:
        record = state.get(entry.path, {})
        action = actions.get(entry.path) if actions is not None else None
        rows.append(
            _row_from_entry(
                config,
                entry,
                record,
                action=action,
                note=notes.get(entry.path, ""),
                uploaded=entry.path in uploaded_paths,
            )
        )
    for key in orphans or []:
        # Orphans are stored objects with no current row. Keep the path relative to the
        # storage prefix when possible.
        path = key
        if config.storage and config.storage.prefix.strip("/"):
            prefix = config.storage.prefix.strip("/") + "/"
            if key.startswith(prefix):
                path = key[len(prefix):]
        rows.append(
            ManifestRow(
                id="",
                lang="",
                recipe="",
                variant=None,
                path=path,
                public_url=_url(config, path) if config.storage else "",
                size=0,
                duration=0.0,
                fingerprint="",
                generate_status="orphan",
                storage_status="stored",
                groups={},
            )
        )
    return rows


def _read_previous(json_path: Path) -> dict[str, dict[str, Any]]:
    """Previous manifest rows by path; an unreadable manifest counts as none."""
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    files = data.get("files", []) if isinstance(data, dict) else []
    rows: dict[str, dict[str, Any]] = {}
    for item in files:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            rows[item["path"]] = item
    return rows


def write_manifest(
    config: Config,
    rows: list[ManifestRow],
    *,
    out_dir: Path | None = None,
    scope: dict[str, Any] | None = None,
    generated_at: str | None = None,
    merge: bool = False,
) -> tuple[Path, Path]:
    """Write manifest.json and manifest.csv.

    With ``merge``, files outside this run's scope keep their previous entry, so a
    filtered run never shrinks the manifest.
    """
    out = out_dir or paths.project_dir(config)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "manifest.json"
    csv_path = out / "manifest.csv"

    by_path: dict[str, dict[str, Any]] = {}
    if merge:
        by_path = _read_previous(json_path)
    for row in rows:
        by_path[row.path] = row.as_dict()
    files = [by_path[path] for path in sorted(by_path)]

    payload = {
        "speakr2": __version__,
        "project": config.project,
        "generated_at": generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scope": scope or make_scope("generate", list(config.languages), {}, filtered=False),
        "files": files,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        for data in files:
            item = dict(data)
            item["groups"] = json.dumps(item.get("groups", {}), ensure_ascii=False, sort_keys=True)
            writer.writerow(item)
    return json_path, csv_path


def _group_key(row: ManifestRow, groups: list[str]) -> tuple[str, ...]:
    return tuple(row.groups.get(g, "") for g in groups)


def _is_orphan(row: ManifestRow) -> bool:
    return row.generate_status == "orphan"


def write_report(
    config: Config,
    rows: list[ManifestRow],
    *,
    title: str = "Report",
    notes: list[str] | None = None,
    out_dir: Path | None = None,
) -> Path:
    out = out_dir or paths.project_dir(config)
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "report.md"
    non_orphans = [r for r in rows if not _is_orphan(r)]
    orphans = [r for r in rows if _is_orphan(r)]

    lines: list[str] = [f"# {config.project} {title}", ""]
    if notes:
        lines += [*notes, ""]

    lines += ["## Totals by language", ""]
    lines += [
        "| Language | Files | New | Changed | Unchanged | Missing text | "
        "Stored | Pending | Failed | Not checked | Size |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for lang in sorted({r.lang for r in non_orphans if r.lang}):
        lang_rows = [r for r in non_orphans if r.lang == lang]
        gen = Counter(r.generate_status for r in lang_rows)
        store = Counter(r.storage_status for r in lang_rows)
        size = sum(r.size for r in lang_rows)
        lines.append(
            f"| {lang} | {len(lang_rows)} | {gen['new']} | {gen['changed']} | "
            f"{gen['unchanged']} | {gen['missing-text']} | {store['stored']} | "
            f"{store['pending']} | {store['failed']} | {store['not-checked']} | "
            f"{size / 1_000_000:.2f} MB |"
        )
    if not non_orphans:
        lines.append("| (none) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.00 MB |")

    lines += ["", "## Files by group", ""]
    groups = list(config.groups)
    for lang in sorted({r.lang for r in non_orphans if r.lang}):
        lines.append(f"### {lang}")
        lines.append("")
        lang_rows = [r for r in non_orphans if r.lang == lang]
        seen: set[tuple[str, ...]] = set()
        for row in lang_rows:
            key = _group_key(row, groups)
            if key in seen:
                continue
            seen.add(key)
            block = [r for r in lang_rows if _group_key(r, groups) == key]
            label = (
                " / ".join(f"{g}={v}" for g, v in zip(groups, key, strict=False) if v)
                or "(no group)"
            )
            gen = Counter(r.generate_status for r in block)
            changed = gen["new"] + gen["changed"]
            size_mb = sum(r.size for r in block) / 1_000_000
            lines.append(
                f"- {label}: {len(block)} files, {size_mb:.2f} MB, {changed} new/changed"
            )
            for item in block:
                lines.append(
                    f"  - `{item.path}` ({item.generate_status}, "
                    f"{item.storage_status}, {item.duration:.2f}s)"
                )
        lines.append("")

    lines += ["## What changed this run", ""]
    changed_rows = [
        r
        for r in rows
        if r.generate_status in {"new", "changed"}
        or r.storage_status in {"pending", "failed"}
        or _is_orphan(r)
    ]
    if not changed_rows:
        lines.append("Nothing changed.")
    else:
        gen = Counter(r.generate_status for r in rows)
        store = Counter(r.storage_status for r in rows)
        parts = [
            f"{gen[s]} {s}" for s in GENERATE_STATUSES if gen[s]
        ] + [f"{store[s]} {s}" for s in STORAGE_STATUSES if store[s]]
        lines.append(", ".join(parts) or "Nothing changed.")
        lines.append("")
        for row in changed_rows[:200]:
            label = row.path or row.id or "(item)"
            note = f" — {row.storage_note}" if row.storage_note else ""
            lines.append(
                f"- {row.generate_status}/{row.storage_status}: {label}{note}"
            )
        if len(changed_rows) > 200:
            lines.append(f"- ... and {len(changed_rows) - 200} more")

    if orphans:
        lines += [
            "",
            "## Orphans",
            "",
            "Stored files no current row points to. Speakr2 never deletes them.",
            "",
        ]
        for row in orphans:
            lines.append(f"- `{row.path}`")

    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report_path
