"""Manifest and human report for a run.

``manifest.json`` is a public contract for other projects: its fields and status
values are documented in docs/manifest.md and covered by tests. ``manifest.csv``
holds the same rows for spreadsheets. ``report.md`` is the human summary.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from speakr2 import __version__, paths
from speakr2.config import Config
from speakr2.generate import Entry, load_state
from speakr2.upload import public_url

__all__ = [
    "MANIFEST_FIELDS",
    "STATUSES",
    "ManifestRow",
    "build_rows",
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
    "status",
    "groups",
]

STATUSES = ["new", "changed", "unchanged", "uploaded", "failed", "missing-text", "orphan"]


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
    status: str
    groups: dict[str, str]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _url(config: Config, path: str) -> str:
    if config.storage is None or not path:
        return ""
    return public_url(config, path)


def _status_for(
    entry: Entry,
    state: dict[str, dict[str, Any]],
    uploaded_paths: set[str] | None,
    action: str | None = None,
) -> str:
    record = state.get(entry.path, {})
    fp = entry.fingerprint or str(record.get("fingerprint", ""))
    uploaded = record.get("uploaded")

    if action is not None:
        # Upload context: map upload outcomes to the public manifest status values.
        if action in ("upload", "replace"):
            # actually uploaded this run -> uploaded; dry-run would-upload keeps generate status
            if uploaded_paths is not None and entry.path in uploaded_paths:
                return "uploaded"
            if fp and uploaded == fp:
                return "uploaded"
            return entry.status if entry.status in ("new", "changed", "unchanged") else "new"
        if action == "unchanged":
            return "uploaded"  # already stored with same content
        if action == "missing-text":
            return "missing-text"
        if action in ("failed", "not-generated", "out-of-date"):
            return "failed"
        return "failed"

    if entry.status == "missing-text":
        return "missing-text"
    if entry.status == "failed":
        return "failed"
    if uploaded_paths is not None and entry.path in uploaded_paths:
        return "uploaded"
    if fp and uploaded == fp:
        return "uploaded"
    if entry.status in ("new", "changed", "unchanged", "preview"):
        # preview is a generate mode; manifest records it as new content not yet in normal files.
        return "new" if entry.status == "preview" else entry.status
    return entry.status


def build_rows(
    config: Config,
    entries: list[Entry],
    *,
    uploaded_paths: set[str] | None = None,
    state: dict[str, dict[str, Any]] | None = None,
    orphans: list[str] | None = None,
    actions: dict[str, str] | None = None,
) -> list[ManifestRow]:
    """Build manifest rows.

    `actions` maps entry.path to an upload action (upload/replace/unchanged/...). When
    provided, status is derived from the action so upload manifests use the public status
    values. When omitted, status comes from the generate entry/state.
    """
    state = load_state(paths.state_file(config)) if state is None else state
    rows: list[ManifestRow] = []
    for entry in entries:
        record = state.get(entry.path, {})
        action = actions.get(entry.path) if actions is not None else None
        rows.append(
            ManifestRow(
                id=entry.row_id,
                lang=entry.lang,
                recipe=entry.recipe,
                variant=entry.variant,
                path=entry.path,
                public_url=_url(config, entry.path),
                size=entry.size or int(record.get("size", 0)),
                duration=entry.duration or float(record.get("duration", 0.0)),
                fingerprint=entry.fingerprint or str(record.get("fingerprint", "")),
                status=_status_for(entry, state, uploaded_paths, action),
                groups=dict(entry.groups),
            )
        )
    for key in orphans or []:
        # Orphans are stored objects with no current row. Keep path as the object key relative
        # to the storage prefix when possible.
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
                status="orphan",
                groups={},
            )
        )
    return rows


def write_manifest(
    config: Config, rows: list[ManifestRow], *, out_dir: Path | None = None
) -> tuple[Path, Path]:
    out = out_dir or paths.project_dir(config)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "manifest.json"
    csv_path = out / "manifest.csv"
    payload = {
        "speakr2": __version__,
        "project": config.project,
        "files": [row.as_dict() for row in rows],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        for row in rows:
            data = row.as_dict()
            data["groups"] = json.dumps(data["groups"], ensure_ascii=False, sort_keys=True)
            writer.writerow(data)
    return json_path, csv_path


def _group_key(row: ManifestRow, groups: list[str]) -> tuple[str, ...]:
    return tuple(row.groups.get(g, "") for g in groups)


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
    non_orphans = [r for r in rows if r.status != "orphan"]
    orphans = [r for r in rows if r.status == "orphan"]

    lines: list[str] = [f"# {config.project} {title}", ""]
    if notes:
        lines += [*notes, ""]

    lines += ["## Totals by language", ""]
    lines += [
        "| Language | Files | New | Changed | Unchanged | Uploaded | Failed | "
        "Missing text | Size |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for lang in sorted({r.lang for r in non_orphans if r.lang}):
        lang_rows = [r for r in non_orphans if r.lang == lang]
        counts = Counter(r.status for r in lang_rows)
        size = sum(r.size for r in lang_rows)
        lines.append(
            f"| {lang} | {len(lang_rows)} | {counts['new']} | {counts['changed']} | "
            f"{counts['unchanged']} | {counts['uploaded']} | {counts['failed']} | "
            f"{counts['missing-text']} | {size / 1_000_000:.2f} MB |"
        )
    if not non_orphans:
        lines.append("| (none) | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.00 MB |")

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
            counts = Counter(r.status for r in block)
            changed = counts["new"] + counts["changed"]
            size_mb = sum(r.size for r in block) / 1_000_000
            lines.append(
                f"- {label}: {len(block)} files, {size_mb:.2f} MB, {changed} new/changed"
            )
            for item in block:
                lines.append(f"  - `{item.path}` ({item.status}, {item.duration:.2f}s)")
        lines.append("")

    lines += ["## What changed this run", ""]
    changed_statuses = {"new", "changed", "uploaded", "failed", "missing-text", "orphan"}
    changed_rows = [r for r in rows if r.status in changed_statuses]
    if not changed_rows:
        lines.append("Nothing changed.")
    else:
        counts = Counter(r.status for r in rows)
        summary = ", ".join(f"{counts[s]} {s}" for s in STATUSES if counts[s])
        lines.append(summary or "Nothing changed.")
        lines.append("")
        for row in changed_rows[:200]:
            label = row.path or row.id or "(item)"
            lines.append(f"- {row.status}: {label}")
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
