# Configuration reference

One YAML file per project. Paths in it are relative to the file's folder. The example in
[`examples/quiz/quiz.yaml`](../examples/quiz/quiz.yaml) uses every part below.

```yaml
project: quiz-example

source:
  file: quiz.xlsx
  layout: wide
  tables:
    items:
      tab: Questions
      id: ID
      skip_when: { Status: Needs change }

languages:
  en: { engine: kokoro, voice: bf_emma, speed: 0.92 }
  hi: { engine: kokoro, voice: hf_alpha }
  es: { engine: kokoro, voice: ef_dora }

audio: { format: mp3, bitrate: 40k, channels: 1, sample_rate: 24000, loudness: -16 }

sounds:
  ticks-3s: sounds/ticks-3s.wav
  ticks-5s: sounds/ticks-5s.wav
  ticks-8s: sounds/ticks-8s.wav
  chime: sounds/chime.wav

variants:
  think: [3, 5, 8]

recipes:
  question:
    table: items
    for_each_variant: think
    steps:
      - say: "{Question}"
      - pause: 0.4
      - sound: "ticks-{think}s"
      - sound: chime
      - say: "{Answer}"
      - pause: 0.3
      - say: "{Fact}"
    path: "audio/{lang}/{Topic|slug}/l{Level}/{ID}-t{think}.mp3"

groups: [Topic, Level]

storage:
  kind: s3
  bucket: example-audio-bucket
  public_base_url: https://audio.example.com
  cache_control: "public, max-age=86400"
```

## Top level

| Key | Required | Meaning |
| --- | --- | --- |
| `project` | yes | Name used for the output folder `out/<project>/`. Lower-case letters, digits, `.`, `_` and `-`. |
| `source` | yes | The spreadsheet and its tables. |
| `languages` | yes | At least one language, keyed by code (`en`, `hi`, `es`, `pt-BR`). |
| `audio` | no | Output format and audio settings. Defaults are shown below. |
| `sounds` | no | Named WAV sound effects. |
| `variants` | no | Lists of values that make several files per row. |
| `recipes` | yes | At least one recipe: how a row becomes a file. |
| `groups` | no | Columns used to group uploads and reports (`[Topic, Level]`). |
| `storage` | no | S3-compatible upload target. Required by `upload`, `verify` and `run`. |

Unknown keys are refused, so a typo is reported instead of ignored.

## `source`

| Key | Default | Meaning |
| --- | --- | --- |
| `file` | required | `.xlsx`, `.csv` or `.json` file, relative to the config. |
| `layout` | `wide` | `wide`, `long` or `tabs`. See [Layouts](#layouts). |
| `language_column` | `Language` | Column naming the language in `long` layout. |
| `tables` | required | One or more logical tables, keyed by name. |

Each table:

| Key | Default | Meaning |
| --- | --- | --- |
| `id` | required | Column holding a unique id per row. |
| `tab` | none | Worksheet name for `.xlsx`. Not used for CSV/JSON. |
| `file` | none | Use a different file for this table only. |
| `skip_when` | `{}` | Skip a row when a column holds one of the given values. Values may be a single value or a list. |

Column names are literal (case-sensitive).

### Layouts

| Layout | Shape |
| --- | --- |
| `wide` | One row per item, one column per language: `Question (en)`, `Question (hi)`, `Question (es)`. |
| `long` | One row per item per language, with a `Language` column holding the language name or code. |
| `tabs` | The same columns in a worksheet per language, named `en`, `hi`, `es`. |

A row with no text in a language is skipped for that language only and reported as
`missing-text`. If the language is marked `optional`, empty text is a warning instead of an error.

## `languages`

```yaml
languages:
  en:
    engine: kokoro
    voice: bf_emma
    speed: 0.92
    lexicon: lexicons/en.txt
    optional: false
```

| Key | Default | Meaning |
| --- | --- | --- |
| `engine` | required | A registered engine name: `kokoro` or `fake`. See [engines](engines.md). |
| `voice` | required | A voice id the engine offers. |
| `speed` | `1.0` | Speaking rate, greater than 0 and at most 3. |
| `lexicon` | none | Word-list file, UTF-8, one entry per line: `word` or `word = respelling`. |
| `optional` | `false` | Missing text is a warning, not an error. |

List voices with `speakr2 voices -c config.yaml`, and check a voice for a language with
`speakr2 validate`.

## `audio`

```yaml
audio: { format: mp3, bitrate: 40k, channels: 1, sample_rate: 24000, loudness: -16 }
```

| Key | Default | Meaning |
| --- | --- | --- |
| `format` | `mp3` | `mp3`, `wav` or `ogg`. A recipe's `path` must end in this extension. |
| `bitrate` | `64k` | MP3/OGG bitrate such as `40k` or `96k`. Ignored for WAV. |
| `channels` | `1` | `1` (mono) or `2` (stereo). Stereo plays speech on both sides. |
| `sample_rate` | `24000` | 8000, 16000, 22050, 24000, 32000, 44100 or 48000 Hz. |
| `loudness` | `-16` | Target integrated loudness in LUFS, from -40 to 0. Finished files are measured and corrected to land within about 0.1 LU. |

## `sounds`

Named WAV files: 16-bit or 24-bit PCM, mono or stereo, at a common sample rate (8–96 kHz). Each is
converted to the project's `audio` sample rate and channels when loaded. Paths are relative to the
config.

Sound names may use the recipe's variant placeholder, such as `ticks-{think}s`; only the variant
placeholder is allowed, because sounds are files named in the config. Validate checks that a sound
exists for every variant value.

## `variants`

```yaml
variants:
  think: [3, 5, 8]
```

A recipe with `for_each_variant: think` makes one file per value. Its `path` must include
`{think}` so the files do not collide. Variant values can be numbers or short strings.

## `recipes`

```yaml
recipes:
  question:
    table: items
    for_each_variant: think
    steps:
      - say: "{Question}"
      - pause: 0.4
      - sound: "ticks-{think}s"
      - sound: chime
      - say: "{Answer}"
      - pause: 0.3
      - say: "{Fact}"
    path: "audio/{lang}/{Topic|slug}/l{Level}/{ID}-t{think}.mp3"
```

| Key | Default | Meaning |
| --- | --- | --- |
| `table` | required | A table from `source.tables`. |
| `for_each_variant` | none | A variant name from `variants`. |
| `steps` | required | At least one step, run in order. |
| `path` | required | Output path relative to `out/<project>/files/`. Must include `{lang}` when there is more than one language, and the variant placeholder when `for_each_variant` is set. Must end in `audio.format`. |

Steps:

| Step | Meaning |
| --- | --- |
| `say: "{Column}"` | Speak a column. In wide layout the column is resolved per language (`Question` → `Question (hi)`). |
| `pause: 0.4` | Silence in seconds, 0–60. |
| `sound: name` | Play a sound from `sounds` once. |
| `repeat: { sound: name, times: 5, every: 1.0 }` | Play the sound every `every` seconds, `times` times. `times` may be a number or one placeholder such as `{think}`. |

Template placeholders in `say`, `sound`, `repeat.times` and `path`:

| Placeholder | Value |
| --- | --- |
| `{Column}` | The cell in that column. For `Question` in wide layout, the language column. |
| `{Column|slug}` | The cell, lower-cased with spaces and punctuation turned into `-`, for paths. `lower` and `upper` change case without slugging. |
| `{lang}` | The language code. |
| `{ID}` | Any column, as written. |
| `{think}` | The current value of the recipe's variant. |

Rows whose text is empty for a language are skipped for that language only. Numeric cells are
spoken as digits; validation warns so you can write the number as words if the voice reads it
badly.

## `groups`

`groups: [Topic, Level]` groups files in the report and upload plan, and in the manifest's
`groups` object. Language is always the first group. Group values are slugged in the upload plan's
script names; the audio file paths still come from each recipe's `path`.

## `storage`

```yaml
storage:
  kind: s3
  bucket: example-audio-bucket
  public_base_url: https://audio.example.com
  prefix: quiz/                          # optional
  cache_control: "public, max-age=86400" # optional
```

| Key | Default | Meaning |
| --- | --- | --- |
| `kind` | required | Only `s3` today. Cloudflare R2 uses the S3 interface. |
| `bucket` | required | Bucket name. |
| `public_base_url` | required | Public address of the bucket or custom domain, used for `public_url` and `verify`. |
| `prefix` | `""` | Folder inside the bucket that every path goes under. |
| `cache_control` | `public, max-age=86400` | `Cache-Control` header for uploaded files. An edited row is remade at the same address, so a long lifetime keeps serving the old clip. |

Keys are never written in the config. Use environment variables (or a `.env` file next to the config
or in the current folder): `SPEAKR2_S3_ENDPOINT`, `SPEAKR2_S3_KEY_ID`, `SPEAKR2_S3_SECRET`. See
[Cloudflare R2 setup](r2.md).

## Commands and filters

```sh
speakr2 inspect table.xlsx                 # describe a table and draft a config
speakr2 validate -c config.yaml           # check rows, scripts, voices, files
speakr2 voices -c config.yaml             # list voices
speakr2 voices -c config.yaml --sample    # sample lines per language
speakr2 generate -c config.yaml           # new and changed files
speakr2 generate -c config.yaml --sample 1  # one file per language into preview/
speakr2 upload -c config.yaml             # dry run
speakr2 upload -c config.yaml --yes       # really upload
speakr2 verify -c config.yaml             # check public URLs
speakr2 run -c config.yaml --yes          # validate + generate + upload + map
```

`generate`, `upload`, `verify` and `run` accept:

- `--lang hi,es` — only these languages.
- `--where Topic=Animals Level=1` — only rows matching every pair (case-insensitive values).
- `upload`/`run`: `--yes` to really upload, `--changed` to upload only files not yet uploaded as
  they are now.

## What a run writes

Everything goes under `out/<project>/` next to the config:

| Path | Contents |
| --- | --- |
| `files/` | Generated files, at their recipe paths. |
| `preview/` | `--sample` files. Never uploaded or recorded. |
| `state.json` | Fingerprints and upload state, used to skip unchanged files. |
| `cache/lines/` | Spoken lines, so a shared line is spoken once. |
| `manifest.json`, `manifest.csv` | Every file and its status. Public contract: [manifest.md](manifest.md). |
| `report.md` | Totals per language, files by group, what changed. |
| `upload-plan.md` | Upload commands and hand-upload scripts per language/group. |

`out/` is git-ignored and generated audio should never be committed.
