# Changes to the spec

Decisions made while building that SPEC.md does not spell out. SPEC.md itself stays unchanged; this file records where the build goes beyond or narrows it.

## Step 1: config

- **`languages.<code>.optional`** (default `false`). SPEC.md's validate table says missing text is a warning "if the language is optional" but gives no setting; this adds one.
- **`source.language_column`** (default `Language`) names the language column in the long layout.
- **`source.tables.<name>.file`** lets one table come from a different file than `source.file`.
- **`storage.prefix`** (default empty) puts every path under a folder in the bucket.
- **Path rules.** A recipe's `path` must be relative, use `/`, stay inside its folder (no `..`), end in the extension of `audio.format`, include `{lang}` when there is more than one language, and include the variant placeholder when the recipe uses `for_each_variant`. This makes the "two rows would write the same file" check in validate rarer.
- **Template filters** are `slug`, `lower` and `upper`. `slug` makes lower-case ASCII names and fails on text with no Latin letters, such as a Devanagari topic name, rather than producing an empty folder name.
- **Secret-looking keys** (`secret`, `token`, `password`, `key_id` and similar) in `storage` are refused with a pointer to the `SPEAKR2_S3_*` environment variables. Every other unknown setting anywhere in the config is also an error, so typos are caught.
- **Exit codes:** 0 success, 1 problems found, 2 command-line misuse, 3 command not built yet.

## Step 2: readers and inspect

- **Language labels.** Languages may be written as codes (`hi`) or names (`Hindi`, `हिन्दी`, `Español`) in column suffixes, the `Language` column and tab names. `Question [hi]` works as well as `Question (hi)`.
- **Tab layout with several tables.** `tab` may be a pattern such as `"Words {lang}"`. Without it, tabs are found by language code or name (`en` or `English`).
- **Wide layout fallback.** A plain column such as `Question` is used for any language that has no `Question (xx)` column of its own.
- **CSV.** UTF-8 with or without a byte-order mark; comma, semicolon or tab separated. Other encodings are refused with a message to save as UTF-8.
- **Blank cells** and cells holding only spaces count as empty. Whole-number cells such as `1.0` read as `1`.
- **`inspect --out FILE`** picks where the draft goes (default `speakr2.draft.yaml`). It will not replace an existing draft without `--force`.
- **Draft voices.** Drafts use the spec's example Kokoro voices (`bf_emma`, `hf_alpha`, `ef_dora`, `ff_siwis`). Languages with no Kokoro voice get a placeholder marked CONFIRM.
- **Devanagari group columns** are left out of the drafted file path, since `slug` needs Latin letters.

## Step 3: validate

- **Missing text, two cases.** The spec says a row missing a language is skipped for that language "with a warning", but its validate table calls empty required text an error. Validate treats them separately:
  - A row with *no* spoken text at all in a language is a **warning**. The row is skipped for that language only and reported as `missing-text`.
  - A row with *some* text but an empty required cell, such as a question with no answer, is an **error**. In a language marked `optional: true` it is a warning instead, and the row is skipped.
- **Wrong script** is an error for any word written in another script, even one word. A word in that language's word list is allowed, for example `DNA` in a Hindi word list.
- **Word list format.** One entry per line, `word` or `word = respelling`; `#` starts a comment. An entry may hold several words (`New Delhi`).
- **Unknown words.** Until the voice engine arrives in step 4, words are suspected when they are capitalised mid-sentence (likely names) or written in capitals (abbreviations), and are not in the word list. This applies to Latin-script languages only. Each word is reported once per language. Engines will add a real dictionary check.
- **Long text** warns above 300 characters. Engines may set their own limit later.
- **Fixed text in a recipe**, such as `say: "Question: {Question}"`, warns, because the words would be read the same in every language.
- **Shared-text fallback** (step 2) warns when a language uses a plain shared column because it has no column of its own.

## Step 4: voice engines

- **Kokoro runs through kokoro-onnx, not sherpa-onnx** (decided by the product owner on 2026-12-14). sherpa-onnx 2.0 reads Kokoro text only in English and Chinese: it dropped espeak-ng, which turned Hindi and Spanish text into speech sounds. kokoro-onnx runs the same Kokoro v1.0 model and voices for every language, reading text with espeak-ng. SPEC.md is updated to match.
  - Configs still say `engine: kokoro`. A sherpa-onnx engine can be added later as another entry in `speakr2/engines/`, for example for English only, without touching anything else.
  - espeak-ng (GPL-3.0) is only a dependency installed by pip. None of its code is in this repository. The README's licence section names it.
- **Model files** are `kokoro-v1.0.onnx` (325 MB) and `voices-v1.0.bin` (28 MB) from the kokoro-onnx release `model-files-v1.0`, checked against pinned SHA-256 sums. They are cached in `%LOCALAPPDATA%\speakr2\cache`, `~/Library/Caches/speakr2` or `~/.cache/speakr2`; `SPEAKR2_CACHE` overrides this.
- **Word-list respellings.**
  - A plain respelling is read as one lower-case word by the line's language rules: `n-GOH-zee` is read as `ngohzee`, because espeak-ng spells out capitals letter by letter.
  - Phonemes between slashes (`/ŋɡˈəʊzi/`) are used exactly.
  - A listed word with no respelling is read as written.
- **Unknown words.** espeak-ng pronounces any word by rule, so Kokoro cannot tell validate which words it does not know. Validate keeps its step 3 checks: names mid-sentence and capital-letter abbreviations.
- **Voice checks.** Validate now reports an unknown engine, an unknown voice, or a voice for another language (for example `bf_emma` for Hindi) as an error.
- **Long text** is split at sentence ends (including the Hindi `।`) into pieces of up to 250 characters, joined with a 0.25-second pause.
- **Silent audio** is encoded without loudness levelling, which cannot measure silence.
- **`speakr2 voices`** lists every Kokoro voice by language. With `-c` it checks the configured voices; with `--sample` it writes the same 5 lines per language to `out/<project>/voices/`, or to `--out`. The lines include a plural possessive and a rare name.

## Step 5: generate

- **Output folders.** Everything goes under `out/<project>/` next to the config, which git ignores:
  - `files/`: files at their recipe paths;
  - `preview/`: `--sample` files, never recorded or uploaded;
  - `state.json`: each file's fingerprint, size and length;
  - `cache/lines/`: spoken lines.
- **Fingerprints** cover the spoken text after templates are filled in, the language, the engine and model version, voice, speed, word-list contents, the steps in order (pauses, repeat counts and beats), the sound files' contents and the audio settings. A file is also rebuilt if it was deleted. A Speakr2 format number lets a future release rebuild everything once if it changes how files are put together.
- **The line cache** is keyed by text, language, engine version, voice, speed and word list, so lines survive between runs: `--force` re-encodes every file without speaking anything again.
- **`repeat`** plays the sound at the start of each beat (`every` seconds), so `times: 5, every: 1.0` lasts 5 seconds whatever the sound's length.
- **Validation errors stop generate** before anything is made. Warnings are counted in the summary.
- **Rows with no text** in a language, or partial text in an optional language, are recorded as `missing-text` and made in no file.
- **A line that fails** fails only the files that use it. Failed files are not recorded, so the next run tries them again, and generate exits with code 1.
- **`--where`** compares values ignoring case, so `Topic=animals` matches `Animals` and `Level=1` matches a cell holding the number 1. Naming a column no table has is an error.
- **`--sample N`** takes the first N files per language in table order.
- **CPU cores.** Lines are spoken one at a time, because the voice model already uses every core for each line and espeak-ng is not safe to run in parallel threads. Joining and encoding then run in parallel, one ffmpeg process per core.

## Step 6: upload and verify

- **Already stored means same content.** Upload compares each file's MD5 with the ETag storage reports, which for a file sent in one piece is its MD5. This catches files uploaded by hand too. Each object also carries its fingerprint as `speakr2-fingerprint` metadata.
- **Only generated, up-to-date files are uploaded.** A file in scope is reported and skipped in two cases. If it was never generated, it is `not-generated`. If its row changed since generate, it is `out-of-date`, so stale audio never goes out. Either makes upload exit with code 1.
- **Validation errors stop upload**, as they stop generate.
- **`--changed`** means files whose current version Speakr2 has not yet uploaded. Speakr2 records each upload in `state.json`; a file it finds already stored counts as uploaded. The step 1 help text said "changed in the last run", which stops meaning anything after a run that changed nothing.
- **Orphans** are stored files under the storage prefix that no row in any language points to now: deleted rows, renamed paths, text removed. They are listed on every upload, dry run or not, and never deleted.
- **Order.** Speakr2 uploads only audio today, so the spec's "index file goes last" rule has nothing to apply to yet. The code marks where an index upload would go, after the audio.
- **Headers.** `Content-Type` comes from the file type (`audio/mpeg`, `audio/wav`, `audio/ogg`).
- **Cache lifetime is a setting, one day by default** (decided by the product owner). SPEC.md asked for "a long cache lifetime". That was wrong: an edited row is remade at the same address, so a long cache keeps serving the old clip.
  - A new `storage.cache_control` setting gives the `Cache-Control` header, `public, max-age=86400` by default. The config reference explains the trade-off: shorter means edits show sooner, longer means fewer downloads.
  - SPEC.md's upload section, config reference and example config are corrected.
  - A new value applies to files uploaded from then on. Files already stored with the same content keep the header they were uploaded with.
- **Keys.**
  - The three settings come from the environment, or from a `.env` file next to the config or in the current folder. Only `SPEAKR2_*` names are read, and a value already in the environment wins. `.env.example` shows the names.
  - Every storage error has the endpoint, key id and secret replaced by their names before it is printed. Tests send a failing request and check all output and every file a run writes. They also check that nothing git tracks looks like a filled-in key.
- **A config without `storage`** is valid for inspect, validate and generate. Upload and verify say the section is missing.
- **Verify** asks each public address for headers only. A file passes if the address answers 200, the content type matches, and the size equals the local file. It needs no keys.
- **CI.** Installing ffmpeg now gives up after 5 minutes and tries once more. On PR 5 a stalled package mirror hung one job for 10 minutes.

## Sounds: picked by variant, WAV input

Requested by the first project using Speakr2. SPEC.md's config reference and example quiz are updated to match.

- **Variant placeholders in sound names.** A `sound` step or a `repeat` step's `sound` can use the recipe's variant placeholder, such as `sound: "ticks-{think}s"`. It is filled in from the current variant, the same way `say` text and `path` are.
  - Only the variant placeholder is allowed. Sounds are files named in the config, so a row value such as `{ID}` cannot pick one; the config is refused with a message saying so. A placeholder in a recipe with no `for_each_variant` is refused too.
  - Validate tries every variant value. A missing sound is an error naming the recipe, the variant and the sound, for example `recipes.question, think=8: no sound 'ticks-8s' in sounds (from 'ticks-{think}s')`. Errors stop generate and upload.
  - The fingerprint records the sound each file actually uses, so replacing `ticks-5s.wav` remakes only the 5-second files.
- **The example quiz** now plays a ticking clip picked by thinking time (`ticks-3s`, `ticks-5s`, `ticks-8s`) instead of repeating one tick. `repeat` is still available and also takes the placeholder.
- **Sound files are WAV:** uncompressed PCM, 16-bit or 24-bit, mono or stereo, at a common rate (8, 11.025, 16, 22.05, 24, 32, 44.1, 48, 88.2 or 96 kHz). The extended header that editors often write for 24-bit and stereo files is read too.
  - Validate checks every sound file. Anything else gets an error saying what the file is and how to export it, such as `chime.wav is 32-bit floating-point WAV; export it as 16-bit or 24-bit PCM WAV, mono or stereo`. MP3 files named `.wav` are recognised.
- **Converted to the project's audio settings when loaded.**
  - Sounds are converted to `audio.sample_rate` and `audio.channels`, and each file is now put together at those settings rather than at the voice's own rate. Speech is resampled to match when the two differ.
  - In a stereo project, speech plays on both sides. A stereo sound in a mono project is mixed down by averaging its two sides; ffmpeg's default mix is 3 dB louder than either side.
# Step 7

## Manifest, report and upload plan

- `speakr2 generate`, `speakr2 upload` and `speakr2 run` write `out/<project>/manifest.json`,
  `manifest.csv`, `report.md` and `upload-plan.md`.
- The manifest format is a public contract, documented in `docs/manifest.md` and covered by tests.
- The upload plan has one block per language/group scope with the matching Speakr2 command and
  hand-upload scripts (`.ps1` and `.sh`) using `wrangler r2 object put` with the config's
  `cache_control`.
- `speakr2 run` performs validate + generate + upload (dry run unless `--yes`) and writes the
  mapping outputs.

## Manifest contract change: one status per question

The first draft had a single `status` field mixing generation and storage. That made two different
questions share one value, so a file could not say both "unchanged" and "failed to upload". The
contract now answers each question separately:

- `generate_status` is `new`, `changed`, `unchanged`, `missing-text` or `orphan`.
- `storage_status` is `stored`, `pending`, `failed` or `not-checked`.
- `storage_note` carries the reason for a failure and is empty otherwise.

A generation failure is not a generate status: the file keeps its last known `generate_status`
(or `new` if it was never made), and the failure appears as `storage_status: failed` with a note.

Filtered runs (`--lang` or `--where`) now merge into the previous manifest instead of replacing it,
so the manifest never shrinks because one language was regenerated. The top-level `generated_at`
and `scope` record when the run happened and what it covered (`command`, `languages`, `where`,
`filtered`).

Each case has an example in `docs/manifest.md` and a test in `tests/test_manifest.py`:
`new/stored`, `changed/pending`, `unchanged/stored`, `missing-text/not-checked`,
`new/failed` with a note, and `orphan/stored`.
# Loudness fix

## Finished files land on the configured loudness

- Finished MP3s measured about 0.6 LU quieter than `audio.loudness` (for example `-24.1` for a
  target of `-23.5`). The offset was the same across recipes and did not depend on the voice.
- Two things caused it. Levelling was done in a single `loudnorm` pass, which both measures and
  adjusts and lands about a decibel from its target. Encoding to MP3 then moves ebur128's gating
  blocks slightly (the encoder adds frames at the start and end), which shifts the measured
  integrated loudness again.
- `encode` now runs loudnorm twice: one pass measures the joined audio, and the second applies a
  linear gain from those measurements. It then measures the finished file with `ebur128` and, if it
  is more than 0.1 LU from the target, re-encodes once with the target corrected by the difference.
  Silence still skips levelling.
- New `tests/test_audio.py` generates the example quiz at `-16` and `-23.5` LUFS and checks that the
  encoded MP3 measures within ±0.2 LU of its target.

# Step 8

## Example quiz, launch docs and community files

- `examples/quiz/` is an invented 12-question quiz: two topics, two levels, English, Hindi and
  Spanish, with thinking-time ticks and a chime. `make_example.py` regenerates `quiz.xlsx` and the
  WAV sounds from code; both are committed so a fresh clone can run the quick start.
- `README.md` is rewritten around a five-minute quick start using the example quiz, per-language
  sample clips, how it works in five steps, limits and licences.
- New docs: `docs/config.md` (every setting), `docs/languages.md` (French worked example),
  `docs/engines.md` (the engine interface) and `docs/r2.md` (Cloudflare R2 setup).
- New `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, issue forms and a pull request template.
- Three short clips in `docs/samples/` (about 42 KB in total) are the only audio committed besides
  the example sounds.
- `SPEC.md` cleanup: removed the internal build brief, research links to third-party apps, and
  personal names in the decisions table. Product requirements are unchanged.
- History scan: no keys, tokens, private keys or real client data found. Findings kept rather than
  rewritten (on request): six old commit messages carry an AI-tool co-author trailer, and seven old
  commits use a personal email as author. New commits use the GitHub noreply address.
