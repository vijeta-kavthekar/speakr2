# Changelog

Notable changes to Speakr2. The format follows [Keep a Changelog](https://keepachangelog.com/),
and versions follow [Semantic Versioning](https://semver.org/). The manifest format is a public
contract; changes to it are called out here.

## v0.1.2

### Fixed

- `speakr2 verify` now strips HTTP ETag quotes and weak `W/` prefixes before comparing a plain MD5, including real Cloudflare R2 double-quoted ETags. This catches re-uploaded files that have the same size.
- Upload-plan hand-upload scripts locate files relative to the script's own location and can be run from any current directory. Plan commands and `-c` paths are normalized to work from the stated project folder.
- Shell and PowerShell hand-upload scripts stop at the first failed upload, report the failed file, and return a non-zero exit status.

## v0.1.1

### Added

- `speakr2 generate` builds only new and changed files, with a spoken-line cache shared across
  files. `--sample N` makes previews per language; `--lang` and `--where` narrow the run.
- `speakr2 upload` copies changed files to any S3-compatible store (Cloudflare R2 is documented),
  dry run by default. It never deletes; stored files no row uses are reported as orphans.
- `speakr2 verify` checks that every file answers at its public URL with the right type and size.
- `speakr2 run` does validate, generate, upload and map in one command.
- Every run writes `manifest.json`, `manifest.csv`, `report.md` and `upload-plan.md` under
  `out/<project>/`. The manifest is a documented public contract in
  [docs/manifest.md](docs/manifest.md).
- Example project in `examples/quiz/`: 12 invented questions, two topics, two levels, in
  English, Hindi and Spanish, with thinking-time sounds and a chime. Regenerate it with
  `python examples/quiz/make_example.py`.
- Documentation: configuration reference, adding a language (French worked example), adding a
  voice engine, Cloudflare R2 setup, manifest format.
- Three short sample clips in `docs/samples/`.

### Changed

- `speakr2 verify` now updates the manifest: files it checks get `storage_status` `stored` when the public URL answers and the file matches, or `failed` with a `storage_note` otherwise. Matching uses the response ETag when it is a plain MD5, otherwise the reported size.
- `upload-plan.md` states that all commands and paths are relative to the project folder (the folder that contains the config).
- Finished audio now lands on `audio.loudness`. Levelling measures the joined audio, applies a
  linear second pass, then measures the encoded file and corrects once, so MP3 frame padding
  no longer leaves files about 0.6 LU quiet. The default target remains -16 LUFS.

### Fixed

- Manifest writes merge filtered runs into the previous manifest instead of dropping files that
  were outside the run's scope.
- Known issue: on real Kokoro voice files, loudness can land within ±0.3 LU of the target; 4 of
  the 108 example files measured -16.3 LUFS against a -16 LUFS target. The synthetic
  two-target tests still assert ±0.2 LU and pass. See
  [#11](https://github.com/vijeta-kavthekar/speakr2/issues/11).
