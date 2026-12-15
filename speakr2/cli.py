"""The ``speakr2`` command line."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from speakr2 import __version__
from speakr2.audio import AudioError
from speakr2.cache import CacheError
from speakr2.config import Config, ConfigError, load_config
from speakr2.engines import EngineError
from speakr2.readers import ReaderError
from speakr2.storage import StorageError

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_USAGE = 2
EXIT_NOT_BUILT = 3


class UsageError(Exception):
    """The command line asked for something that does not fit the config."""


# ---------------------------------------------------------------- filters


def parse_langs(value: str | None, config: Config) -> list[str]:
    """``--lang hi,es`` as a list; every language in the config when not given."""
    if not value:
        return list(config.languages)
    langs = [part.strip() for part in value.split(",") if part.strip()]
    unknown = [lang for lang in langs if lang not in config.languages]
    if unknown:
        known = ", ".join(config.languages)
        raise UsageError(f"--lang: {', '.join(unknown)} not in this config (it has: {known})")
    return list(dict.fromkeys(langs))


def parse_where(items: Sequence[str] | None) -> dict[str, str]:
    """``--where Topic=Animals Level=1`` as ``{"Topic": "Animals", "Level": "1"}``."""
    where: dict[str, str] = {}
    for item in items or ():
        column, sep, value = item.partition("=")
        column, value = column.strip(), value.strip()
        if not sep or not column or not value:
            raise UsageError(f"--where: {item!r} should look like Column=value")
        if column in where:
            raise UsageError(f"--where: {column} is given twice")
        where[column] = value
    return where


# ---------------------------------------------------------------- commands


def _load(args: argparse.Namespace) -> Config:
    config = load_config(args.config)
    args.langs = parse_langs(getattr(args, "lang", None), config)
    args.where_filter = parse_where(getattr(args, "where", None))
    return config


def _describe(config: Config) -> str:
    langs = ", ".join(config.languages)
    recipes = ", ".join(config.recipes)
    return f"project {config.project}: languages {langs}; recipes {recipes}"


def cmd_validate(args: argparse.Namespace) -> int:
    from speakr2.validate import validate

    config = _load(args)
    report = validate(config, args.langs)
    print(report.format())
    return EXIT_OK if report.ok else EXIT_PROBLEMS


def cmd_inspect(args: argparse.Namespace) -> int:
    from speakr2.inspect import draft_config, inspect_file, report

    out: Path = args.out
    if out.exists() and not args.force:
        raise UsageError(
            f"{out} already exists; use --force to replace it or --out to pick another"
        )
    found = inspect_file(args.file)
    print(report(found))
    out.write_text(draft_config(found, out), encoding="utf-8")
    print(f"\nDraft config written to {out}. Check every line marked CONFIRM before using it.")
    return EXIT_OK


def cmd_voices(args: argparse.Namespace) -> int:
    from speakr2.engines import ENGINES, EngineError, get_engine

    if args.config is None:
        if args.sample:
            raise UsageError("--sample needs a project config: speakr2 voices -c FILE --sample")
        for name in ENGINES:
            if name == "fake":
                continue
            engine = get_engine(name)
            print(f"Engine {name}:")
            by_lang: dict[str, list[str]] = {}
            for voice in engine.voices():
                by_lang.setdefault(voice.lang, []).append(f"{voice.id} ({voice.description})")
            for lang, names in by_lang.items():
                print(f"  {lang}: {', '.join(names)}")
        return EXIT_OK

    config = _load(args)
    problems = 0
    for lang in args.langs:
        spec = config.languages[lang]
        try:
            problem = get_engine(spec.engine).check_voice(lang, spec.voice)
        except EngineError as exc:
            problem = str(exc)
        status = f"problem: {problem}" if problem else "ok"
        print(f"{lang}: {spec.engine} {spec.voice} at speed {spec.speed} ({status})")
        problems += bool(problem)
    if problems or not args.sample:
        return EXIT_PROBLEMS if problems else EXIT_OK
    from speakr2.voices import make_samples

    out = args.out or config.resolve("out") / config.project / "voices"
    for path in make_samples(config, args.langs, out):
        print(f"  wrote {path}")
    print(f"\nSample lines are in {out}. Ask a fluent speaker to approve each voice.")
    return EXIT_OK


def _run_scope(args: argparse.Namespace, command: str) -> tuple[dict[str, Any], bool]:
    """The manifest ``scope`` for this run, and whether the run was filtered."""
    from speakr2.manifest import make_scope

    filtered = args.lang is not None or bool(args.where_filter)
    return make_scope(command, args.langs, args.where_filter, filtered=filtered), filtered


def cmd_generate(args: argparse.Namespace) -> int:
    from speakr2 import paths
    from speakr2.generate import GenerateError, generate
    from speakr2.manifest import build_rows, write_manifest, write_report
    from speakr2.plan import write_upload_plan

    config = _load(args)
    if args.sample is not None and args.sample < 1:
        raise UsageError("--sample: give a number of files per language, 1 or more")
    try:
        result = generate(
            config, args.langs, args.where_filter, sample=args.sample, force=args.force
        )
    except GenerateError as exc:
        if exc.report is not None:
            print(exc.report.format(), file=sys.stderr)
        print(f"speakr2: nothing generated: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    folder = paths.preview_dir(config) if args.sample else paths.files_dir(config)
    print(f"Generated {config.project} into {folder}")
    print(result.summary(args.langs))
    if result.warnings:
        print(f"{result.warnings} validation warning(s); run speakr2 validate to see them.")
    rows = build_rows(config, result.entries)
    out = paths.project_dir(config)
    if not args.sample:
        scope, filtered = _run_scope(args, "generate")
        write_manifest(config, rows, out_dir=out, scope=scope, merge=filtered)
        write_report(config, rows, title="generate report", out_dir=out)
        write_upload_plan(config, rows, config_path=str(args.config), out_dir=out)
        print(f"Manifest, report and upload plan written to {out}")
    for entry in result.entries:
        if entry.status == "failed":
            print(f"  failed: {entry.path} ({entry.location}): {entry.error}", file=sys.stderr)
    return EXIT_OK if result.ok else EXIT_PROBLEMS


def _storage(config: Config) -> Any:
    from speakr2.storage.s3 import S3Storage, load_env_file
    from speakr2.upload import storage_spec

    load_env_file(config.base_dir, Path.cwd())
    return S3Storage(storage_spec(config).bucket)


def cmd_upload(args: argparse.Namespace) -> int:
    from speakr2 import paths
    from speakr2.generate import GenerateError
    from speakr2.manifest import build_rows, write_manifest, write_report
    from speakr2.plan import write_upload_plan
    from speakr2.upload import upload

    config = _load(args)
    try:
        result = upload(
            config,
            _storage(config),
            args.langs,
            args.where_filter,
            changed=args.changed,
            yes=args.yes,
        )
    except GenerateError as exc:
        if exc.report is not None:
            print(exc.report.format(), file=sys.stderr)
        print(f"speakr2: nothing uploaded: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    spec = config.storage
    assert spec is not None  # upload() refuses a config without storage
    where = f"{spec.bucket}/{spec.prefix.strip('/')}".rstrip("/")
    if result.dry_run:
        print(f"Dry run for {config.project} to {where}: nothing was uploaded.")
    else:
        print(f"Uploaded {result.uploaded} file(s) of {config.project} to {where}.")
    print(result.summary())
    action_map: dict[str, str] = {item.entry.path: item.action for item in result.items}
    rows = build_rows(
        config,
        [item.entry for item in result.items],
        uploaded_paths=result.uploaded_paths,
        orphans=result.orphans,
        actions=action_map,
    )
    out = paths.project_dir(config)
    scope, filtered = _run_scope(args, "upload")
    write_manifest(config, rows, out_dir=out, scope=scope, merge=filtered)
    write_report(config, rows, title="upload report", out_dir=out)
    write_upload_plan(config, rows, config_path=str(args.config), out_dir=out)
    print(f"Manifest, report and upload plan written to {out}")
    for item in result.of("failed"):
        print(f"  failed: {item.key}: {item.error}", file=sys.stderr)
    if result.dry_run and result.of("upload", "replace"):
        print("Add --yes to upload.")
    return EXIT_OK if result.ok else EXIT_PROBLEMS


def cmd_verify(args: argparse.Namespace) -> int:
    from speakr2.generate import GenerateError
    from speakr2.upload import storage_spec
    from speakr2.verify import verify

    config = _load(args)
    base_url = storage_spec(config).public_base_url
    try:
        result = verify(config, args.langs, args.where_filter)
    except GenerateError as exc:
        print(f"speakr2: nothing verified: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    print(f"Checked {len(result.checks)} file(s) at {base_url}")
    print(result.summary())
    for check in result.checks:
        if not check.ok:
            detail = check.problem or "failed"
            print(f"  failed: {check.entry.path}: {detail}", file=sys.stderr)
    return EXIT_OK if result.ok else EXIT_PROBLEMS
    return EXIT_OK if result.ok else EXIT_PROBLEMS


def cmd_run(args: argparse.Namespace) -> int:
    """Validate, generate, upload and map in one go."""
    from speakr2 import paths
    from speakr2.generate import GenerateError, generate
    from speakr2.manifest import build_rows, write_manifest, write_report
    from speakr2.plan import write_upload_plan
    from speakr2.upload import upload

    config = _load(args)
    # 1) validate+generate
    try:
        gen = generate(config, args.langs, args.where_filter)
    except GenerateError as exc:
        if exc.report is not None:
            print(exc.report.format(), file=sys.stderr)
        print(f"speakr2: run stopped before upload: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    print(f"Generated {config.project}")
    print(gen.summary(args.langs))
    rows = build_rows(config, gen.entries)
    out = paths.project_dir(config)
    scope, filtered = _run_scope(args, "generate")
    write_manifest(config, rows, out_dir=out, scope=scope, merge=filtered)
    write_report(config, rows, title="run report (after generate)", out_dir=out)
    write_upload_plan(config, rows, config_path=str(args.config), out_dir=out)

    # 2) upload (dry run unless --yes)
    if config.storage is None:
        print("No storage section in config; skipping upload.")
        print(f"Manifest, report and upload plan written to {out}")
        return EXIT_OK if gen.ok else EXIT_PROBLEMS
    try:
        up = upload(config, _storage(config), args.langs, args.where_filter, yes=args.yes)
    except GenerateError as exc:
        if exc.report is not None:
            print(exc.report.format(), file=sys.stderr)
        print(f"speakr2: run stopped at upload: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    spec = config.storage
    where = f"{spec.bucket}/{spec.prefix.strip('/')}".rstrip("/")
    if up.dry_run:
        print(f"Dry run for {config.project} to {where}: nothing was uploaded.")
    else:
        print(f"Uploaded {up.uploaded} file(s) of {config.project} to {where}.")
    print(up.summary())
    action_map: dict[str, str] = {item.entry.path: item.action for item in up.items}
    notes_map: dict[str, str] = {
        item.entry.path: item.error for item in up.items if item.error
    }
    rows = build_rows(
        config,
        [item.entry for item in up.items],
        uploaded_paths=up.uploaded_paths,
        orphans=up.orphans,
        actions=action_map,
        notes=notes_map,
    )
    scope, filtered = _run_scope(args, "run")
    write_manifest(config, rows, out_dir=out, scope=scope, merge=filtered)
    notes = [
        (
            f"Generate: {gen.count('new')} new, {gen.count('changed')} changed, "
            f"{gen.count('unchanged')} unchanged, {gen.count('missing-text')} missing text, "
            f"{gen.count('failed')} failed."
        ),
        (
            f"Upload: {'dry run' if up.dry_run else f'{up.uploaded} uploaded'}; "
            f"{len(up.orphans)} orphan(s) in storage."
        ),
    ]
    write_report(config, rows, title="run report", notes=notes, out_dir=out)
    write_upload_plan(config, rows, config_path=str(args.config), out_dir=out)
    print(f"Manifest, report and upload plan written to {out}")
    if up.dry_run and up.of("upload", "replace"):
        print("Add --yes to upload.")
    return EXIT_OK if (gen.ok and up.ok) else EXIT_PROBLEMS


def _not_built(name: str) -> Callable[[argparse.Namespace], int]:
    def run(args: argparse.Namespace) -> int:
        if getattr(args, "config", None):
            config = _load(args)
            print(f"Config OK: {_describe(config)}")
        print(f"speakr2 {name} is not built yet.", file=sys.stderr)
        return EXIT_NOT_BUILT

    return run


# ---------------------------------------------------------------- parser


def _add_config(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-c", "--config", required=True, type=Path, metavar="FILE", help="project config (YAML)"
    )


def _add_filters(p: argparse.ArgumentParser) -> None:
    p.add_argument("--lang", metavar="CODES", help="only these languages, comma separated: hi,es")
    p.add_argument(
        "--where",
        nargs="+",
        metavar="COLUMN=VALUE",
        help="only rows matching every pair: --where Topic=Animals Level=1",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="speakr2",
        description="Turn rows of text in a spreadsheet into multilingual audio files.",
    )
    parser.add_argument("--version", action="version", version=f"speakr2 {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    p = sub.add_parser("inspect", help="describe a table, detect languages, draft a config")
    p.add_argument("file", type=Path, help="spreadsheet to inspect (.xlsx, .csv or .json)")
    p.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path("speakr2.draft.yaml"),
        metavar="FILE",
        help="where to write the draft config (default: speakr2.draft.yaml)",
    )
    p.add_argument("--force", action="store_true", help="replace the draft if it exists")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("validate", help="check the config, rows, scripts and unknown words")
    _add_config(p)
    p.add_argument("--lang", metavar="CODES", help="only these languages, comma separated")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("voices", help="list voices; make sample lines in every language")
    p.add_argument("-c", "--config", type=Path, metavar="FILE", help="project config (YAML)")
    p.add_argument("--sample", action="store_true", help="make the same sample lines per language")
    p.add_argument("--lang", metavar="CODES", help="only these languages, comma separated")
    p.add_argument("--out", type=Path, metavar="FOLDER", help="where to write the samples")
    p.set_defaults(func=cmd_voices)

    p = sub.add_parser("generate", help="make audio for new and changed rows")
    _add_config(p)
    _add_filters(p)
    p.add_argument("--sample", type=int, metavar="N", help="make N files per language to preview/")
    p.add_argument("--force", action="store_true", help="rebuild even unchanged files")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("upload", help="upload audio to storage (dry run without --yes)")
    _add_config(p)
    _add_filters(p)
    p.add_argument(
        "--changed",
        action="store_true",
        help="only files not yet uploaded by Speakr2 as they are now",
    )
    p.add_argument("--yes", action="store_true", help="really upload; without it, only report")
    p.set_defaults(func=cmd_upload)

    p = sub.add_parser("verify", help="check every file answers at its public URL")
    _add_config(p)
    _add_filters(p)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("run", help="validate, generate, upload and map in one go")
    _add_config(p)
    _add_filters(p)
    p.add_argument("--yes", action="store_true", help="really upload; without it, only report")
    p.set_defaults(func=cmd_run)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # Hindi and other non-Latin text must print on any console.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result: int = args.func(args)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return EXIT_PROBLEMS
    except (ReaderError, EngineError, AudioError, CacheError, StorageError) as exc:
        print(f"speakr2: {exc}", file=sys.stderr)
        return EXIT_PROBLEMS
    except UsageError as exc:
        parser.print_usage(sys.stderr)
        print(f"speakr2: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return result


if __name__ == "__main__":
    raise SystemExit(main())
