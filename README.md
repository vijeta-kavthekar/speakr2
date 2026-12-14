# Speakr2

[![tests](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml/badge.svg)](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml)

Turn rows of text in a spreadsheet into finished audio files in several languages, upload them to cloud storage, and get back a mapping of every file.

> **Status: early development.** The config format, spreadsheet readers, `inspect` and `validate` work; audio generation is being built step by step. See [SPEC.md](SPEC.md) for the full design.

## What it does

1. **Inspect** a spreadsheet and draft a config.
2. **Validate** every row in every language.
3. **Generate** audio with a free, open voice model (Kokoro), only for rows that changed.
4. **Upload** to S3-compatible storage such as Cloudflare R2, dry run first.
5. **Map** every file in a manifest.

Version 1 covers English, Hindi and Spanish. More languages are added in the config alone.

## Try the development version

Requires Python 3.11 or later.

```sh
pip install git+https://github.com/vijeta-kavthekar/speakr2
speakr2 --help
speakr2 inspect my-table.xlsx            # describe the table and draft a config
speakr2 validate -c speakr2.draft.yaml
```

## Developing

```sh
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # on Windows: .venv\Scripts\pip
pytest
ruff check . && ruff format --check .
mypy
```

## Licence

Apache 2.0. See [LICENSE](LICENSE).
