# Speakr2

[![tests](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml/badge.svg)](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml)

Turn rows of text in a spreadsheet into finished audio files in several languages, upload them to cloud storage, and get back a mapping of every file.

> **Status: early development.** `inspect`, `validate`, `voices`, `generate`, `upload` and `verify` work; the manifest and upload plan are being built. See [SPEC.md](SPEC.md) for the full design.

## What it does

1. **Inspect** a spreadsheet and draft a config.
2. **Validate** every row in every language.
3. **Generate** audio with a free, open voice model (Kokoro), only for rows that changed.
4. **Upload** to S3-compatible storage such as Cloudflare R2, dry run first.
5. **Map** every file in a manifest.

Version 1 covers English, Hindi and Spanish. More languages are added in the config alone.

## Try the development version

Requires Python 3.11 or later and [ffmpeg](https://ffmpeg.org/download.html) on your PATH.

```sh
pip install git+https://github.com/vijeta-kavthekar/speakr2
speakr2 --help
speakr2 inspect my-table.xlsx                  # describe the table and draft a config
speakr2 validate -c speakr2.yaml
speakr2 voices -c speakr2.yaml --sample        # 5 sample lines per language, for a native speaker
speakr2 generate -c speakr2.yaml --sample 5    # 5 files per language into out/<project>/preview
speakr2 generate -c speakr2.yaml               # every file, into out/<project>/files
speakr2 upload -c speakr2.yaml --lang hi       # dry run: what would be uploaded, replaced or kept
speakr2 upload -c speakr2.yaml --lang hi --yes # upload it
speakr2 verify -c speakr2.yaml --lang hi       # check every file answers at its public address
```

### Storage keys

`upload` needs three settings for your S3-compatible storage (Cloudflare R2 is the documented default). Set them as environment variables, or copy [.env.example](.env.example) to `.env` next to your config. Git ignores `.env`.

```sh
SPEAKR2_S3_ENDPOINT=https://<account id>.r2.cloudflarestorage.com
SPEAKR2_S3_KEY_ID=...
SPEAKR2_S3_SECRET=...
```

Keys are never read from a config, and Speakr2 removes them from every message it prints. Use a token that can only write to the project's bucket. Speakr2 never deletes from storage; files no row uses any more are listed as orphans for you to remove.

The first run downloads the voice model (about 350 MB) once. Later runs only remake files whose text, voice, word list, sounds or audio settings changed.

## Developing

```sh
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # on Windows: .venv\Scripts\pip
pytest
ruff check . && ruff format --check .
mypy
```

## Voice model and licences

Speakr2 is licensed under Apache 2.0. See [LICENSE](LICENSE).

It relies on these separately installed parts. None of their code or files is copied into this repository:

| Part | What it does | Licence |
| --- | --- | --- |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) v1.0 | The voice model. It is downloaded once on first use into a cache folder (`SPEAKR2_CACHE` to move it), never into the repository. | Apache 2.0 |
| [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) | Runs Kokoro with onnxruntime | MIT |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng), via the `espeakng-loader` and `phonemizer-fork` packages | Turns text into speech sounds for every language | GPL-3.0 |
| [ffmpeg](https://ffmpeg.org) | Levels and encodes audio. Install it yourself. | LGPL/GPL |

espeak-ng and phonemizer are GPL-3.0. Speakr2 only uses them as installed Python packages, the same way it uses its other dependencies. If you redistribute Speakr2 bundled together with them, for example as a single executable, check what the GPL asks of you.
