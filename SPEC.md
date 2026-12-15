# Speakr2: multilingual table-to-audio tool spec

Dec 14, 2026 · @Vijeta

## Summary

Speakr2 is an open-source command-line tool that turns rows of text in a spreadsheet into finished audio files in several languages, uploads them to cloud storage and returns a mapping of every file. Any project uses it by writing one config file; the tool itself holds no project-specific code or names.

**Goals**

- **Multilingual from day one.** One run makes audio in every language a project lists, each with its own voice. Version 1 covers English, Hindi and Spanish; French is the next language, added by config alone.
- **Understand any table first.** Before generating anything, it inspects the spreadsheet and proposes how columns map to audio.
- **Config, not code.** Languages, voices, speed, audio format, file naming, sound effects and storage target all live in one project config file.
- **Generate only what changed.** Re-running after editing 3 rows makes only those rows' audio.
- **Upload in scoped batches.** Upload by language and by the groups a project defines (for example topic and level), dry run first.
- **Return a mapping.** Every run writes a manifest: row id, language, file path, public URL, duration, status.
- **Free to run.** Runs on a laptop or in GitHub Actions with a free, open voice model. Paid cloud voices are optional plugins for later.
- **A public repository worth showing.** Clean README, invented example data, tests and a licence, so anyone can try it in five minutes.

**Non-goals for version 1**

- No translation. Each language's text is supplied in the table, written or checked by a fluent speaker.
- No app-specific logic. Projects read the manifest with their own small adapter scripts, kept in their own repositories.
- No web interface.
- No editing of the spreadsheet; it only reads it.

## How it works

Every run follows the same five steps, and each step can be run on its own. Nothing is uploaded until a person has seen the plan.

1. **Inspect.** Read the spreadsheet, list its tabs and columns with sample values, spot which columns hold which language, and draft a config. A person checks and saves the config once per project.
2. **Validate.** Check every row in every language: missing text, duplicate ids, text in the wrong script, words the voice cannot pronounce, rows marked to skip.
3. **Generate.** Build each audio file from a recipe of spoken text, silences and sound effects, using the voice set for that language. Skip any file whose inputs have not changed.
4. **Upload.** Upload to cloud storage for the languages and groups asked for, dry run first. Skip files already there with the same content.
5. **Map.** Write the manifest and an upload report, grouped by language and then by the project's own groups.

`speakr2 run` chains steps 2 to 5 for automatic runs in GitHub Actions.

## Languages and voices

All three launch languages, and French after them, use one free, open model: Kokoro, which is small enough to run quickly on an ordinary laptop or GitHub's standard machines. It runs through kokoro-onnx, which turns text into speech sounds with espeak-ng in every language. Configs name the engine `kokoro`, whatever runtime is underneath.

| Language | Script | Engine | Example voices | Status |
| --- | --- | --- | --- | --- |
| English (UK or US) | Latin | Kokoro | `bf_emma` (UK) | Version 1 |
| Hindi | Devanagari | Kokoro | `hf_alpha`, `hf_beta`, `hm_omega`, `hm_psi` | Version 1 |
| Spanish | Latin | Kokoro | `ef_dora`, `em_alex` | Version 1 |
| French | Latin | Kokoro | `ff_siwis` | Next, config only |

Kokoro is Apache 2.0 licensed. espeak-ng is GPL-3.0 licensed and is installed as a separate package, never copied into this repository. Languages it does not cover can be added later through a second engine, such as sherpa-onnx or a cloud voice, without changing the rest of the tool.

**Rules for voices**

- **One engine interface.** Each engine is one adapter class: list voices, speak a line, report its limits. Version 1 ships Kokoro and a fake engine for tests.
- **Long text is split** at sentence ends and joined with a short pause, since Kokoro reads best in moderate lengths.
- **Word lists per language** for names and rare words: a word alone, or a word with a respelling (`Ngozi = n-goh-zee`) or phonemes (`Ngozi = /ŋɡˈəʊzi/`).
- **Numbers.** Validate warns when digits appear; writing numbers as words in the table is the safe default.
- **Native check before scale.** `speakr2 voices --sample` makes the same 5 lines in every configured language so a fluent speaker approves each voice before a full run.

Sources: [Kokoro languages](https://docsearch.algolia.com/mcp/docs/repo/hexgrad/kokoro), [Kokoro voices](https://huggingface.co/spaces/DevBM/Kokoro-TTS/blob/dda1a58149059bc3b87fa0fa9a088069ea866397/app.py).

## Inputs

Speakr2 takes two inputs: the data table, which holds the words in every language, and the project config, which says how to turn rows into audio. Projects differ only in these two files.

### Data table

Files can be Excel (`.xlsx`, any tab by name), CSV (UTF-8) or JSON (a list of objects). Google Sheets is read through a CSV export in version 1.

Languages can be laid out in any of three ways; the config names which:

| Layout | What it looks like | Best for |
| --- | --- | --- |
| Wide | One row per item, one column per language: `Question (en)`, `Question (hi)`, `Question (es)` | Small projects, side-by-side review |
| Long | One row per item per language, with a `Language` column | Many languages, translators working separately |
| Tab per language | Same columns in tabs named `en`, `hi`, `es` | Giving each translator their own tab |

A row missing a language is skipped for that language only, with a warning, so English can ship before Hindi or Spanish is ready.

### Project config

One YAML file per project, kept in that project's own repository.

| Part | What it sets |
| --- | --- |
| `source` | File, tables, id column, language layout, row filter |
| `languages` | Which languages to make, and the engine, voice, speed and word list for each |
| `audio` | Format, bitrate, channels, sample rate, loudness |
| `sounds` | Named sound-effect files: WAV, 16-bit or 24-bit PCM, mono or stereo, at any common sample rate (8 to 96 kHz). Each is converted to the project's `audio` sample rate and channels when loaded. A `sound` or `repeat` step can pick one by variant, as `ticks-{think}s`. |
| `recipes` | How a row becomes a file, step by step |
| `variants` | Several files per row, such as different pause lengths |
| `paths` and `groups` | File naming and how uploads and reports are grouped |
| `storage` | Where to upload, the public address, an optional `prefix` folder, and `cache_control`: the Cache-Control header for uploaded files, `public, max-age=86400` (one day) by default. An edited row is remade at the same address, so this is how long listeners and CDNs may keep the old clip. Shorter means edits show sooner; longer means fewer downloads. A new value applies to files uploaded from then on. |

The example below ships in the repository as `examples/quiz/` with invented data: a small spoken quiz with topics and levels in three languages. It shows every feature without naming any real project.

```yaml
project: quiz-demo

source:
  file: examples/quiz/quiz.xlsx
  layout: wide                         # wide | long | tabs
  tables:
    items:
      tab: Questions
      id: ID
      skip_when: { Status: Needs change }

languages:
  en:
    engine: kokoro
    voice: bf_emma
    speed: 0.92
    lexicon: lexicons/en.txt
  hi:
    engine: kokoro
    voice: hf_alpha
  es:
    engine: kokoro
    voice: ef_dora
  # fr: { engine: kokoro, voice: ff_siwis }   # adding French later is one line

audio: { format: mp3, bitrate: 40k, channels: 1, sample_rate: 24000, loudness: -16 }

sounds:
  ticks-3s: sounds/ticks-3s.wav         # a ticking sound for each thinking time
  ticks-5s: sounds/ticks-5s.wav
  ticks-8s: sounds/ticks-8s.wav
  chime: sounds/chime.wav

variants:
  think: [3, 5, 8]                     # seconds of thinking time

recipes:
  question:
    table: items
    for_each_variant: think
    steps:
      - say: "{Question}"              # resolves to Question (hi) for Hindi, and so on
      - pause: 0.4
      - sound: "ticks-{think}s"          # picked by thinking time: ticks-3s, ticks-5s, ticks-8s
      - sound: chime
      - say: "{Answer}"
      - pause: 0.3
      - say: "{Fact}"
    path: "audio/{lang}/{Topic|slug}/l{Level}/{ID}-t{think}.mp3"

groups: [Topic, Level]                 # language is always the first group

storage:
  kind: s3                             # Cloudflare R2 uses the S3 interface
  bucket: my-audio-bucket
  public_base_url: https://audio.example.com
  cache_control: "public, max-age=86400"  # optional; one day is the default
```

**Column names resolve per language.** In a wide layout `{Question}` becomes `Question (hi)` when making Hindi; in long and tab layouts it reads the row for that language. Columns like `ID`, `Topic` and `Level` are shared.

**Fixed lines** that are the same for every row, such as a welcome or a level intro, use a second recipe on a small table of their own, so they are translated like everything else.

## Step details

### 1. Inspect

`speakr2 inspect <file>` reads a spreadsheet it has never seen and drafts a config.

- Lists every tab, its row count and its columns, with 3 sample values and a guessed type for each.
- Detects languages from column names (`Question (hi)`), a `Language` column or tab names, and from the script of the text itself.
- Guesses the id column and the text columns worth speaking.
- Writes `speakr2.draft.yaml` with comments marking what a person must confirm. Never generates audio.

### 2. Validate

`speakr2 validate` checks every row in every language and blocks the run only on errors.

| Check | Level | Example |
| --- | --- | --- |
| Required text is empty | Error, or warning if the language is optional | Fact missing for item q-104 in Spanish |
| Duplicate id | Error | Two rows called q-103 |
| Two rows would write the same file | Error | Two topics with the same short name |
| Wrong script for the language | Error | Latin letters in the Hindi column |
| Word the voice does not know | Warning | A rare name missing from the English word list |
| Digits in spoken text | Warning | "7" instead of "seven" |
| Text longer than the voice handles well | Warning | Will be split at sentence ends |
| Row skipped by filter | Info | 4 rows marked Needs change |

### 3. Generate

`speakr2 generate` builds the files.

- **Recipes.** Steps are `say`, `pause`, `sound` and `repeat`. Each `say` uses that language's voice; everything is joined, levelled to the target loudness and encoded.
- **Only what changed.** Each file records a fingerprint of everything that shapes it: text, language, voice settings, word list, sounds and audio settings. A file is rebuilt only when its fingerprint changes. `--force` rebuilds anyway.
- **Spoken lines are cached.** A line shared by several files, such as the same question at 3 thinking times, is spoken once.
- **Filters.** `--lang hi,es` and `--where Topic=Animals Level=1` limit a run.
- **Preview.** `--sample 5` makes 5 files per language to a preview folder.
- **Speed.** Uses all CPU cores.
- **The voice model is downloaded once** and cached outside the repository.

### 4. Upload

`speakr2 upload` copies generated files to any S3-compatible storage. Cloudflare R2 is the documented default.

- **Scoped.** Everything, or only `--lang` and `--where` groups.
- **Dry run by default.** Without `--yes` it only prints what it would upload, replace and leave alone.
- **No wasted uploads.** Skips files already stored with the same fingerprint.
- **Order.** Audio first; any index file a project uploads goes last, so an app never sees an index that points to missing audio.
- **Never deletes** in version 1. Unused files are listed as orphans for a person to remove.
- **Headers.** Correct content type, and the project's `storage.cache_control`: one day by default. An edited row is remade at the same address, not a new one, so a long lifetime would keep serving the old clip.

### 5. Map

Every run writes a mapping in three forms, in `out/<project>/`:

| File | For | Contents |
| --- | --- | --- |
| `manifest.json` | Apps and scripts | Every file: row id, language, recipe, variant, path, public URL, size, duration, fingerprint, generate status, storage status, storage note, groups |
| `manifest.csv` | Pasting back into a spreadsheet | Same, one row per file |
| `report.md` | People | Totals per language, a tree of files by group, and what changed this run |

Status values are `new`, `changed`, `unchanged`, `uploaded`, `failed`, `missing-text` and `orphan`.

## Upload plan by language, group and level

Every generate run also writes `upload-plan.md`: one block per language, then per group in the order of the config's `groups`, each with its file count, size, what changed and the exact command to upload just that block. A person can upload one level in one language without reading any code.

An example block, from the example quiz:

```markdown
### hi / Animals / Level 1      30 files · 2.1 MB · 3 new

Upload with Speakr2 (recommended):
  speakr2 upload -c quiz.yaml --lang hi --where Topic=Animals Level=1 --yes

Upload by hand (fallback):
  .\out\quiz-demo\upload\hi\animals\l1.ps1

New this run:
  q-104-t3.mp3, q-104-t5.mp3, q-104-t8.mp3
```

The same choice exists at every level of grouping:

| Scope | Speakr2 command | Hand-upload script |
| --- | --- | --- |
| One level in one language | `--lang hi --where Topic=Animals Level=1` | `upload/hi/animals/l1.ps1` |
| One topic, all levels, one language | `--lang hi --where Topic=Animals` | `upload/hi/animals/all.ps1` |
| One language | `--lang hi` | `upload/hi/all.ps1` |
| One level in every language | `--where Topic=Animals Level=1` | `upload/all-languages/animals/l1.ps1` |
| Only what changed | `--changed` | `upload/changed.ps1` |
| Everything | no filters | `upload/all.ps1` |

**Hand-upload scripts** come in two forms per block: PowerShell for Windows and shell for Mac and Linux. They use the storage provider's own command-line tool (for R2, `wrangler r2 object put`), so a person can upload without giving Speakr2 any keys.

**After any upload**, `speakr2 verify --lang … --where …` checks that every file in a block answers at its public address.

## Commands, repository and running it

### Commands

| Command | Does |
| --- | --- |
| `speakr2 inspect <file>` | Describe a table, detect languages, draft a config |
| `speakr2 validate -c <config> [--lang …]` | Check rows, scripts and unknown words |
| `speakr2 voices [--sample]` | List voices; make the same sample lines in every configured language |
| `speakr2 generate -c <config> [--lang …] [--where …] [--sample N] [--force]` | Make audio for changed rows |
| `speakr2 upload -c <config> [--lang …] [--where …] [--changed] [--yes]` | Upload, dry run without `--yes` |
| `speakr2 verify -c <config> [--lang …] [--where …]` | Check files answer at their public URLs |
| `speakr2 run -c <config> [filters] --yes` | Validate, generate, upload and map in one go |

### Repository layout

```text
speakr2/
  speakr2/                      Python package
    cli.py  inspect.py  validate.py  generate.py  upload.py  manifest.py  plan.py
    engines/   base.py  kokoro.py  fake.py
    readers/   xlsx.py  csv.py  json.py
    storage/   s3.py
    scripts/   detect.py        language and script detection
  examples/quiz/                invented demo in English, Hindi and Spanish
  docs/                         config reference, adding a language or engine, storage set-up
  tests/
  .github/workflows/test.yml
  .github/workflows/audio.yml   reusable workflow other repositories can call
  README.md  LICENSE  CONTRIBUTING.md  SECURITY.md  CHANGELOG.md
```

- **Language:** Python 3.11 or later; installed with `pip install git+https://github.com/<owner>/speakr2`, and from PyPI once published.
- **Other tools:** ffmpeg for encoding, kokoro-onnx (onnxruntime and espeak-ng) for Kokoro, boto3 for storage, openpyxl and PyYAML for input.
- **Generated audio is never committed.** It lives in cloud storage; projects may commit their manifest so changes are reviewable.

### Running in GitHub Actions

Speakr2 ships a reusable workflow. A project repository calls it in a few lines when its content changes:

1. Install Speakr2 and ffmpeg, with the voice model cached between runs.
2. `speakr2 run -c <project config> --yes`, optionally filtered by language or group.
3. Attach `report.md` and `upload-plan.md` to the run summary and offer `manifest.json` as a download.
4. The calling project then runs its own adapter on the manifest.

A run started by hand from GitHub's website accepts the same language and group filters.

### Security

- Storage keys come from environment variables only: `SPEAKR2_S3_ENDPOINT`, `SPEAKR2_S3_KEY_ID`, `SPEAKR2_S3_SECRET`. In GitHub they are repository secrets; on a laptop, a git-ignored `.env` file.
- Keys never appear in configs, logs, reports, manifests or commits. A test fails the build if one would.
- The tool only processes text written for audio; it never records or stores anyone's voice.

## Open-source readiness

The repository is public from the first commit, so it must read as a finished, trustworthy project to a stranger within a minute.

- **Licence:** Apache 2.0, matching Kokoro.
- **Model licence:** the README names Kokoro and its licence. The model is downloaded on first use, never stored in the repository.
- **README:** one-line pitch, a short audio demo in English, Hindi and Spanish, a 5-minute quick start using `examples/quiz`, the five steps, and links to the docs.
- **Example data only:** every name, question and bucket in the repository is invented. No real project, company or app is mentioned anywhere, including commit messages, tests and issue templates.
- **Quality signals:** tests and a lint check on every push with a status badge, type hints, a CHANGELOG, numbered releases, and issue and pull request templates.
- **Contributor guide:** how to add a language (French as the worked example), a voice engine or a storage provider.
- **Security file:** how to report a problem privately, and a reminder never to paste keys into issues.

## Acceptance criteria

Version 1 is done when every check below passes using only the repository's own example.

- [ ] A fresh clone, following the README alone, produces audio for the example quiz in English, Hindi and Spanish.
- [ ] Adding French means adding one `fr` block to the config, with no code change.
- [ ] Running again with nothing changed generates 0 files and uploads 0 files.
- [ ] Editing one Hindi answer regenerates only that item's Hindi files and uploads only those.
- [ ] A row with no Spanish text is skipped for Spanish only, and reported as `missing-text`.
- [ ] Latin letters in a Hindi column fail validation with the row and column named.
- [ ] Upload without `--yes` changes nothing in storage.
- [ ] Uploading one level in one language touches only that block's files.
- [ ] `upload-plan.md` has a block, a PowerShell script and a shell script for every language, topic and level.
- [ ] `inspect` on a second, differently shaped invented table (long layout, two languages) drafts a config that runs after small edits, with no code changes.
- [ ] No key appears in any log, report, manifest or commit.
- [ ] Automated tests run on every push with the fake engine, finishing in under a minute.

## Phasing

| Phase | Scope |
| --- | --- |
| 1 | Inspect, validate, generate with Kokoro in English, Hindi and Spanish, S3/R2 upload, manifest, upload plan, hand-upload scripts, example quiz, README |
| 2 | French, reusable GitHub Actions workflow, `verify`, publish to PyPI |
| 3 | Optional cloud voices for languages Kokoro lacks, a draft-translation helper marked "needs native review", more storage providers, zip packs per group |

## Decisions

| Decision | Answer |
| --- | --- |
| Name | Speakr2 (repository and command `speakr2`) |
| Owner | Vijeta's personal GitHub account, public repository |
| Launch languages | English, Hindi, Spanish. French next. Marathi out of scope for now |
| Hindi voice check | Vijeta |
| Spanish voice check | A fluent friend of Vijeta's |

## Brief for Claude Code

GitHub is already connected to Claude, so Claude Code can create the repository and push to it. Paste this as the first message in Claude Code, with this spec attached or pasted as `SPEC.md`:

```text
You are building Speakr2, an open-source tool described in SPEC.md. I am the product owner; SPEC.md holds the requirements.

GitHub set-up:
- Use my connected GitHub account. Create a PUBLIC repository named speakr2 under my personal account. If you cannot create repositories, stop and ask me to create it empty, then continue.
- Add SPEC.md to the repository as the first commit, unchanged.
- For every step below, work on its own branch, push it to GitHub and open a pull request with a short summary, what you tested, and anything I need to decide. Wait for my approval before merging, then start the next step from the updated main branch.
- Never push secrets, model files or generated audio. Add a .gitignore for .env, model caches and out/ before anything else.

This repository is public. Use only invented example data. Never mention any real app, company or client in code, docs, tests, commit messages or pull requests.

Steps:
1. Package skeleton, CLI, config loading with schema validation, Apache 2.0 licence, .gitignore, CI running tests and lint.
2. Readers for xlsx, csv and json in wide, long and tab-per-language layouts, then `inspect` with language detection.
3. `validate`, including script checks (Devanagari for Hindi, Latin for English and Spanish) and unknown-word detection.
4. Engine interface, a fake engine for tests, then Kokoro via kokoro-onnx for English, Hindi and Spanish, with the model downloaded once and cached.
5. Recipes, fingerprints, line cache and `generate`.
6. S3-compatible upload (Cloudflare R2 documented), dry run by default, `--lang` and `--where` filters, then `verify`.
7. Manifest (json, csv), report.md, upload-plan.md and per-block PowerShell and shell scripts.
8. examples/quiz in English, Hindi and Spanish, README with quick start, docs, CONTRIBUTING, SECURITY, CHANGELOG, then tag release v0.1.0.

Rules: Python 3.11, keys from environment variables only, never delete from storage. After step 4, put 5 sample MP3s per language in the pull request for my approval: I check Hindi, a friend checks Spanish. Ask me when the spec is unclear rather than guessing, and record any change to the spec in CHANGES.md.
```

Each private project that uses Speakr2 keeps its own config, word lists, sound files and manifest adapter in its own repository.
