"""Upload plan and hand-upload scripts.

Every generate/upload run writes ``upload-plan.md`` and per-block scripts so a
person can upload one language/group/level without reading code. The scripts
use the storage provider's own CLI (Cloudflare R2 via ``wrangler r2 object put``)
and do not need Speakr2 keys.
"""

from __future__ import annotations

import contextlib
import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from speakr2 import paths
from speakr2.config import Config
from speakr2.manifest import ManifestRow
from speakr2.upload import object_key, storage_spec

__all__ = ["write_upload_plan"]


@dataclass(frozen=True)
class Block:
    scope_label: str
    lang: str | None
    where: dict[str, str]
    rows: list[ManifestRow]
    script_rel: str
    ps1_rel: str
    command: str


def _slug_part(value: str) -> str:
    out = []
    for ch in value.lower():
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "-":
            out.append("-")
    slug = "".join(out).strip("-")
    return slug or "all"


def _where_suffix(where: dict[str, str], groups: list[str]) -> str:
    parts: list[str] = []
    for g in groups:
        if g in where:
            v = where[g]
            if g.lower() == "level":
                parts.append(f"l{_slug_part(v)}")
            else:
                parts.append(_slug_part(v))
    return "/".join(parts)


def _script_rel(
    lang: str | None, where: dict[str, str], groups: list[str], changed: bool, all_files: bool
) -> str:
    if changed:
        return "upload/changed"
    if all_files:
        return "upload/all"
    base = f"upload/{lang}" if lang else "upload/all-languages"
    suffix = _where_suffix(where, groups)
    if suffix:
        return f"{base}/{suffix}"
    return f"{base}/all"


def _command(
    config_path: str, lang: str | None, where: dict[str, str], changed: bool, all_files: bool
) -> str:
    parts = ["speakr2", "upload", "-c", config_path]
    if lang:
        parts += ["--lang", lang]
    if where:
        parts += ["--where"] + [f"{k}={v}" for k, v in where.items()]
    if changed:
        parts += ["--changed"]
    if not all_files and not changed:
        # scoped command as shown in spec
        pass
    if all_files:
        # no filters
        parts = ["speakr2", "upload", "-c", config_path]
    parts += ["--yes"]
    # remove duplicate --yes? no
    return " ".join(shlex.quote(p) if " " in p or "{" in p else p for p in parts)


def _display_where(where: dict[str, str], groups: list[str]) -> str:
    return " / ".join(f"{g}={where[g]}" for g in groups if g in where)


def _block_rows(
    rows: list[ManifestRow], lang: str | None, where: dict[str, str]
) -> list[ManifestRow]:
    out = []
    for row in rows:
        if row.generate_status == "orphan" or not row.path:
            continue
        if lang and row.lang != lang:
            continue
        ok = True
        for k, v in where.items():
            if str(row.groups.get(k, "")).casefold() != v.casefold():
                ok = False
                break
        if ok:
            out.append(row)
    return out


def _make_block(
    config: Config,
    rows: list[ManifestRow],
    config_path: str,
    lang: str | None,
    where: dict[str, str],
    *,
    changed: bool = False,
    all_files: bool = False,
) -> Block:
    groups = list(config.groups)
    block_rows = (
        [r for r in rows if r.generate_status != "orphan"]
        if (all_files or changed)
        else _block_rows(rows, lang, where)
    )
    if changed:
        block_rows = [
            r
            for r in block_rows
            if r.generate_status in {"new", "changed"} or r.storage_status == "failed"
        ]
    # scope label
    if changed:
        label = "changed files"
    elif all_files:
        label = "all files"
    else:
        parts = []
        if lang:
            parts.append(lang)
        parts += [f"{g} {where[g]}" for g in groups if g in where]
        label = " / ".join(parts) if parts else "all files"
    rel = _script_rel(lang, where, groups, changed, all_files)
    cmd = _command(config_path, lang, where, changed, all_files)
    return Block(label, lang, where, block_rows, rel + ".sh", rel + ".ps1", cmd)


def _unique_values(
    rows: list[ManifestRow],
    key: str,
    *,
    lang: str | None = None,
    where: dict[str, str] | None = None,
) -> list[str]:
    where = where or {}
    seen: list[str] = []
    for row in rows:
        if row.generate_status == "orphan":
            continue
        if lang and row.lang != lang:
            continue
        ok = True
        for k, v in where.items():
            if str(row.groups.get(k, "")).casefold() != v.casefold():
                ok = False
                break
        if not ok:
            continue
        value = str(row.groups.get(key, ""))
        if value and value not in seen:
            seen.append(value)
    return seen


def build_blocks(
    config: Config, rows: list[ManifestRow], config_path: str = "speakr2.yaml"
) -> list[Block]:
    groups = list(config.groups)
    langs = sorted({r.lang for r in rows if r.lang and r.generate_status != "orphan"})
    blocks: list[Block] = []
    # per language / per group levels
    for lang in langs:
        # one level in one language (deepest blocks first in plan detail)
        if len(groups) >= 2:
            for g0 in _unique_values(rows, groups[0], lang=lang):
                for g1 in _unique_values(rows, groups[1], lang=lang, where={groups[0]: g0}):
                    blocks.append(
                        _make_block(config, rows, config_path, lang, {groups[0]: g0, groups[1]: g1})
                    )
                # one topic all levels
                blocks.append(_make_block(config, rows, config_path, lang, {groups[0]: g0}))
        elif len(groups) == 1:
            for g0 in _unique_values(rows, groups[0], lang=lang):
                blocks.append(_make_block(config, rows, config_path, lang, {groups[0]: g0}))
        # whole language
        blocks.append(_make_block(config, rows, config_path, lang, {}))

    # one level in every language
    if len(groups) >= 2:
        groups[1]
        # collect pairs (g0,g1)
        seen_pairs: set[tuple[str, str]] = set()
        for row in rows:
            if row.generate_status == "orphan":
                continue
            pair = (str(row.groups.get(groups[0], "")), str(row.groups.get(groups[1], "")))
            if all(pair) and pair not in seen_pairs:
                seen_pairs.add(pair)
                blocks.append(
                    _make_block(
                        config, rows, config_path, None, {groups[0]: pair[0], groups[1]: pair[1]}
                    )
                )
    elif len(groups) == 1:
        for g0 in _unique_values(rows, groups[0]):
            blocks.append(_make_block(config, rows, config_path, None, {groups[0]: g0}))

    blocks.append(_make_block(config, rows, config_path, None, {}, changed=True))
    blocks.append(_make_block(config, rows, config_path, None, {}, all_files=True))
    # de-duplicate by script rel
    uniq: list[Block] = []
    seen: set[str] = set()
    for b in blocks:
        if b.script_rel in seen:
            continue
        seen.add(b.script_rel)
        uniq.append(b)
    return uniq


def _write_script(
    config: Config,
    block: Block,
    path: Path,
    project_dir: Path,
    *,
    shell: bool,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if config.storage is None:
        path.write_text(
            "# Add a storage section to the config to generate upload scripts.\n", encoding="utf-8"
        )
        return
    spec = storage_spec(config)
    bucket = spec.bucket
    cache = spec.cache_control
    lines: list[str] = []
    if shell:
        lines += ["#!/usr/bin/env sh", "set -eu", ""]
        lines += [
            f"# {block.scope_label}",
            f"# Upload with Speakr2 instead when you can: {block.command}",
            "",
        ]
        lines += [
            'SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)',
            "",
            "command -v wrangler >/dev/null 2>&1 || { "
            "echo 'wrangler is required (npm install -g wrangler)'; exit 1; }",
            "",
        ]
        for row in block.rows:
            key = object_key(config, row.path)
            local = os.path.relpath(project_dir / "files" / row.path, path.parent)
            local = local.replace("\\", "/")
            # wrangler r2 object put <bucket>/<key> --file ... --content-type ...
            target = f"{bucket}/{key}"
            cmd = [
                "wrangler",
                "r2",
                "object",
                "put",
                target,
                "--file",
                f"$SCRIPT_DIR/{local}",
                "--content-type",
                _content_type(row.path),
                "--cache-control",
                cache,
                "--remote",
            ]
            quoted = []
            for c in cmd:
                if c.startswith("$SCRIPT_DIR/"):
                    rel = c[len("$SCRIPT_DIR/") :]
                    rel = rel.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
                    quoted.append(f'"$SCRIPT_DIR/{rel}"')
                else:
                    quoted.append(shlex.quote(c))
            upload = " ".join(quoted)
            lines.append(f"if ! {upload}; then")
            lines.append(f"  printf 'Upload failed: %s\\n' {shlex.quote(row.path)} >&2")
            lines.append("  exit 1")
            lines.append("fi")
        if not block.rows:
            lines.append("echo 'No files in this block.'")
        lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
    else:
        lines += [
            f"# {block.scope_label}",
            f"# Upload with Speakr2 instead when you can: {block.command}",
            "",
        ]
        lines += [
            "$SCRIPT_DIR = Split-Path -Parent $MyInvocation.MyCommand.Path",
            "$ErrorActionPreference = 'Stop'",
            "if (-not (Get-Command wrangler -ErrorAction SilentlyContinue)) {",
            "  throw 'wrangler is required (install it first)'",
            "}",
            "",
        ]

        def q(s: str) -> str:
            return "'" + s.replace("'", "''") + "'"

        for row in block.rows:
            key = object_key(config, row.path)
            local = os.path.relpath(project_dir / "files" / row.path, path.parent)
            target = f"{bucket}/{key}"
            parts = [
                "&",
                "wrangler",
                "r2",
                "object",
                "put",
                q(target),
                "--file",
                "(Join-Path $SCRIPT_DIR " + q(local) + ")",
                "--content-type",
                q(_content_type(row.path)),
                "--cache-control",
                q(cache),
                "--remote",
            ]
            lines.append(" ".join(parts))
            lines.append("if ($LASTEXITCODE -ne 0) {")
            lines.append(f"  Write-Error {q('Upload failed: ' + row.path)}")
            lines.append("  exit $LASTEXITCODE")
            lines.append("}")
        if not block.rows:
            lines.append("Write-Host 'No files in this block.'")
        lines.append("")
        path.write_text("\r\n".join(lines), encoding="utf-8")


def _content_type(path: str) -> str:
    ext = Path(path).suffix.lower()
    return {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg"}.get(
        ext, "application/octet-stream"
    )


def _plan_config_path(config: Config, config_path: str) -> str:
    """Make -c point to the config from the stated project folder."""
    p = Path(config_path)
    if p.is_absolute():
        resolved = p
    else:
        local = config.base_dir / p
        resolved = local if local.is_file() else p.resolve()
    try:
        rel = os.path.relpath(resolved, config.base_dir)
    except ValueError:
        rel = str(resolved)
    if rel == ".":
        return p.name
    return Path(rel).as_posix()


def write_upload_plan(
    config: Config,
    rows: list[ManifestRow],
    *,
    config_path: str = "speakr2.yaml",
    out_dir: Path | None = None,
) -> Path:
    out = out_dir or paths.project_dir(config)
    out.mkdir(parents=True, exist_ok=True)
    plan_config_path = _plan_config_path(config, config_path)
    blocks = build_blocks(config, rows, config_path=plan_config_path)
    out / "upload"

    # write scripts
    for block in blocks:
        _write_script(config, block, out / block.script_rel, out, shell=True)
        _write_script(config, block, out / block.ps1_rel, out, shell=False)
        # Make shell scripts executable-ish on unix; on windows no-op.
        with contextlib.suppress(OSError):
            (out / block.script_rel).chmod(0o755)

    # write plan
    plan_path = out / "upload-plan.md"
    lines: list[str] = [f"# {config.project} upload plan", ""]
    lines.append(
        "All commands and paths in this plan are relative to the project folder (the folder that "
        "contains the config)."
    )
    lines.append(
        "Upload by language and group. Each block has a Speakr2 command and a hand-upload script "
        "(PowerShell for Windows, shell for Mac/Linux)."
    )
    lines.append("")
    lines.append("After any upload, verify the files answer at their public URLs:")
    lines.append("```sh")
    lines.append(f"speakr2 verify -c {plan_config_path}")
    lines.append("```")
    lines.append("")

    for block in blocks:
        file_rows = [r for r in block.rows if r.generate_status != "orphan"]
        size = sum(r.size for r in file_rows)
        changed = [r for r in file_rows if r.generate_status in {"new", "changed"}]
        new_n = len(changed)
        size_mb = size / 1_000_000
        lines.append(
            f"### {block.scope_label}      {len(file_rows)} files · "
            f"{size_mb:.2f} MB · {new_n} new/changed"
        )
        lines.append("")
        lines.append("Upload with Speakr2 (recommended):")
        lines.append("```sh")
        lines.append(f"  {block.command}")
        lines.append("```")
        lines.append("")
        lines.append("Upload by hand (fallback):")
        lines.append("```text")
        lines.append(f"  .\\out\\{config.project}\\{block.ps1_rel.replace('/', chr(92))}")
        lines.append(f"  out/{config.project}/{block.script_rel}")
        lines.append("```")
        lines.append("")
        if changed:
            lines.append("New/changed this run:")
            names = [Path(r.path).name for r in changed[:20]]
            lines.append("  " + ", ".join(names) + (" ..." if len(changed) > 20 else ""))
            lines.append("")
        else:
            lines.append("New/changed this run: (none)")
            lines.append("")

    plan_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return plan_path
