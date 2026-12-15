# Speakr2

[![tests](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml/badge.svg)](https://github.com/vijeta-kavthekar/speakr2/actions/workflows/test.yml)

**Turn rows of a spreadsheet into finished multilingual audio files, upload them to cloud storage, and get a manifest of every file.**

**Good for:** audio for learning apps and quizzes, language-learning drills, spoken prompts for
apps and phone menus, and accessible versions of written content.

Speakr2 reads a spreadsheet (`.xlsx`, `.csv` or `.json`), speaks each row in every language you
configure, puts the files through recipes (pauses, sound effects, repeated clips), uploads only what
changed to S3-compatible storage, and writes a report and a machine-readable manifest.

## Hear it

Short clips from the example quiz, one per language:

| Language | Sample | Text |
| --- | --- | --- |
| English | [sample-en.mp3](docs/samples/sample-en.mp3) | "What do bees make?" |
| Hindi | [sample-hi.mp3](docs/samples/sample-hi.mp3) | "मधुमक्खियाँ क्या बनाती हैं?" |
| Spanish | [sample-es.mp3](docs/samples/sample-es.mp3) | "¿Qué hacen las abejas?" |

These are three short clips (about 42 KB in total) from the generated example quiz, with the
thinking-time sound effects trimmed off.

## Quick start (about 5 minutes, plus a one-time model download of about 350 MB)

You need:

- **Python 3.11 or later** — check with `python --version` (or `python3 --version`).
- **ffmpeg** on your PATH. Install it with one of these, then open a new terminal:

  | Your system | Command |
  | --- | --- |
  | Windows | `winget install Gyan.FFmpeg` |
  | macOS | `brew install ffmpeg` |
  | Ubuntu / Debian | `sudo apt update && sudo apt install -y ffmpeg` |

  Check with `ffmpeg -version`.

### 1. Get Speakr2

Clone and install it in a virtual environment:

```sh
git clone https://github.com/vijeta-kavthekar/speakr2
cd speakr2
python -m venv .venv
```

Activate the virtual environment and install:

**Windows (PowerShell):**

```powershell
.venv\Scripts\Activate.ps1
pip install -e .
```

If PowerShell refuses to run the activation script, allow it for this window only with
`Set-ExecutionPolicy -Scope Process Bypass`, then activate again.

**macOS / Linux:**

```sh
source .venv/bin/activate
pip install -e .
```

<details>
<summary>Prefer not to clone? Install straight from GitHub</summary>

```sh
pip install git+https://github.com/vijeta-kavthekar/speakr2
```

Then download the example folder from GitHub or use your own spreadsheet. The commands below assume
you are in a checkout so `examples/quiz/quiz.yaml` exists.

</details>

### 2. Check the example quiz

The repository includes an invented quiz in `examples/quiz/`: 12 questions, 2 topics × 2 levels,
in English, Hindi and Spanish, with thinking-time tick sounds and a chime.

```sh
speakr2 validate -c examples/quiz/quiz.yaml
```

You should see `Checked quiz-example: en, hi, es` and `0 error(s), 0 warning(s): ready to generate.`

### 3. Make one preview file per language

```sh
speakr2 generate -c examples/quiz/quiz.yaml --sample 1
```

The first run downloads the Kokoro model files (about 350 MB) once into a cache folder outside the
repository. After that, generating works fully offline. Then it speaks one question in each language
into `examples/quiz/out/quiz-example/preview/`.

On Windows use `speakr2` the same way in PowerShell or Command Prompt after activating the venv.

### 4. Generate for real, or only what you want

```sh
speakr2 generate -c examples/quiz/quiz.yaml
```

That makes all 108 files (12 questions × 3 thinking times × 3 languages) into
`examples/quiz/out/quiz-example/files/`. The full set takes a few minutes on a laptop. Filter by
language or by topic and level:

```sh
speakr2 generate -c examples/quiz/quiz.yaml --lang en --where Topic=Animals Level=1
```

Running again with nothing changed makes 0 files. Edit one Hindi answer and only that question's
Hindi files are remade.

### 5. Look at the outputs

After generating, `examples/quiz/out/quiz-example/` holds:

- `manifest.json` and `manifest.csv` — every file with its id, language, path, size, duration,
  generate and storage status, groups and public URL (format: [docs/manifest.md](docs/manifest.md)).
- `report.md` — totals per language, files by group, and what changed.
- `upload-plan.md` — upload commands and hand-upload scripts for every language, topic and level.
  All commands and paths are relative to the project folder (the folder containing the config).

Uploading is a dry run until you add `--yes`, and needs storage keys: see
[docs/r2.md](docs/r2.md) for Cloudflare R2 setup.

## How it works

1. **Inspect** — `speakr2 inspect my-table.xlsx` describes the tabs and columns and drafts a config.
2. **Validate** — `speakr2 validate -c config.yaml` checks every row in every language (missing
   text, duplicate ids, wrong script, unknown words, digits) before anything is made.
3. **Generate** — `speakr2 generate -c config.yaml` speaks each row with a free, open voice model
   (Kokoro), joins the recipe's pauses and sounds, levels it to your target loudness and encodes
   MP3/WAV/OGG. Only files whose inputs changed are rebuilt; spoken lines are cached.
4. **Upload** — `speakr2 upload -c config.yaml` copies changed files to any S3-compatible storage
   (Cloudflare R2 is the documented default). Without `--yes` it is a dry run. It never deletes
   files; unused stored files are listed as orphans for you to remove.
5. **Map** — every run writes the manifest, report and upload plan above. `speakr2 run` does
   validate, generate and upload (dry run unless `--yes`) in one command, and
   `speakr2 verify` checks that uploaded files answer at their public URLs. It also updates
   the manifest's storage status for the files it checks.

## Limits

- **No translation.** Speakr2 speaks the text in your table. You supply each language's text.
- **Languages tested:** English, Hindi and Spanish, with the `bf_emma`, `hf_alpha` and `ef_dora`
  voices. Other Kokoro voices, including French (`ff_siwis`), work by adding one block to the
  config — see [docs/languages.md](docs/languages.md). French is not covered by the end-to-end tests.
- **One row, one id.** Rows without text in a language are skipped for that language only and
  reported as `missing-text`.
- **Storage:** only S3-compatible storage today, with Cloudflare R2 documented. Keys come from
  environment variables, never from the config.
- **No app-specific code.** Other projects read `manifest.json` with their own small adapter
  scripts, kept in their own repositories.
- **Voice quality** depends on the Kokoro model and espeak-ng phonemes. Use a word list
  (`lexicon`) for names and words the voice mispronounces.

## Documentation

- [Configuration reference](docs/config.md) — every setting in the YAML config.
- [Manifest format](docs/manifest.md) — the public contract of `manifest.json` and `manifest.csv`.
- [Adding a language](docs/languages.md) — a worked French example.
- [Adding a voice engine](docs/engines.md) — the engine interface and how to register one.
- [Cloudflare R2 setup](docs/r2.md) — bucket, token, env vars, upload and verify.
- [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Changelog](CHANGELOG.md).

## Development

```sh
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # on Windows: .venv\Scripts\pip
pytest
ruff check . && ruff format --check .
mypy
```

Tests use a fake voice engine and never download the model. The example quiz is rebuilt with
`python examples/quiz/make_example.py`.

## Voice model and licences

Speakr2 is licensed under [Apache 2.0](LICENSE).

It relies on these separately installed parts. None of their code or files is copied into this
repository:

| Part | What it does | Licence |
| --- | --- | --- |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) v1.0 | The voice model. Downloaded once on first use into a cache folder (`SPEAKR2_CACHE` to move it), never into the repository. | Apache 2.0 |
| [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) | Runs Kokoro with onnxruntime | MIT |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng), via the `espeakng-loader` and `phonemizer-fork` packages | Turns text into speech sounds for every language | GPL-3.0 |
| [ffmpeg](https://ffmpeg.org) | Levels and encodes audio. Install it yourself. | LGPL/GPL |

The example quiz data, sounds and clips are invented and released under the same Apache 2.0 licence
as Speakr2. espeak-ng and phonemizer are GPL-3.0; Speakr2 only uses them as installed packages. If
you redistribute Speakr2 bundled together with them, for example as a single executable, check what
the GPL asks of you.
