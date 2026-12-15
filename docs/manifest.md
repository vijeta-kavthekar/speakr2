# Manifest format (public contract)

`speakr2 generate`, `speakr2 upload` and `speakr2 run` write `out/<project>/manifest.json` and
`out/<project>/manifest.csv`. Other projects may read `manifest.json`; treat this format as a
public contract.

## Files

- `manifest.json` — machine-readable manifest.
- `manifest.csv` — the same rows, one per file, for spreadsheets (`groups` is a JSON object).
- `report.md` — human summary (totals per language, files by group, what changed).
- `upload-plan.md` — upload blocks and hand-upload scripts.

## `manifest.json`

```json
{
  "speakr2": "0.1.1",
  "project": "quiz-demo",
  "generated_at": "2026-01-02T03:04:05Z",
  "scope": {
    "command": "generate",
    "languages": ["en", "hi"],
    "where": {"Topic": "Animals"},
    "filtered": true
  },
  "files": [
    {
      "id": "q-101",
      "lang": "en",
      "recipe": "question",
      "variant": "think=3",
      "path": "audio/en/animals/l1/q-101-t3.mp3",
      "public_url": "https://audio.example.com/audio/en/animals/l1/q-101-t3.mp3",
      "size": 12345,
      "duration": 4.2,
      "fingerprint": "<sha256>",
      "generate_status": "new",
      "storage_status": "pending",
      "storage_note": "",
      "groups": {"Topic": "Animals", "Level": "1"}
    }
  ]
}
```

## Top-level fields

| Field | Type | Meaning |
| --- | --- | --- |
| `speakr2` | string | Version of Speakr2 that wrote the manifest. |
| `project` | string | Project name from the config. |
| `generated_at` | string | When this manifest was written, UTC ISO 8601 (`YYYY-MM-DDTHH:MM:SSZ`). |
| `scope` | object | What this run covered. See below. |
| `files` | array | One object per file, sorted by `path`. |

### `scope`

| Field | Type | Meaning |
| --- | --- | --- |
| `command` | string | `generate`, `upload`, or `run` (the last write wins). |
| `languages` | array of strings | Languages this run covered. |
| `where` | object | Group filters this run covered, e.g. `{"Topic": "Animals"}`. Empty when unfiltered. |
| `filtered` | boolean | True when `--lang` or `--where` limited the run. |

A **filtered run merges into the previous manifest**: files outside the filter keep their last
known entry, so `manifest.json` never shrinks because you ran `--lang en`. A full run replaces the
manifest.

## Fields (per file)

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Row id from the source table. Empty for orphan records. |
| `lang` | string | Language code (`en`, `hi`, `es`, ...). Empty for orphan records. |
| `recipe` | string | Recipe name. |
| `variant` | string or null | Variant value, e.g. `think=3`, or null when no variant. |
| `path` | string | File path relative to the project's generated-files folder / storage key suffix. |
| `public_url` | string | Public URL when `storage.public_base_url` is configured, else empty. |
| `size` | integer | File size in bytes (0 when unknown/missing). |
| `duration` | number | Duration in seconds. |
| `fingerprint` | string | Content fingerprint (SHA-256) used for change detection. |
| `generate_status` | string | What generation did to this file. One of the values below. |
| `storage_status` | string | Where this file stands in storage. One of the values below. |
| `storage_note` | string | Why storage is `failed`, or empty. |
| `groups` | object | Configured group values for the row (e.g. topic/level). |

## `generate_status`

| Value | Meaning | Example |
| --- | --- | --- |
| `new` | Generated for the first time. | A new row `q-101` produced `q-101-t3.mp3`. |
| `changed` | Regenerated because its text or voice settings changed. | The question text was edited. |
| `unchanged` | Output already matches the current inputs; nothing was written. | Re-running with no edits. |
| `missing-text` | The row has no text for this language; skipped for that language only. | `hi` column empty on an English-only row. |
| `orphan` | A stored object exists but no current row points to it. Speakr2 never deletes orphans. | A question was removed from the table. |

Generation failures are **not** a generate status: the file keeps its last known `generate_status`
(or `new` if it was never made) and the failure shows up as `storage_status: "failed"` with a
`storage_note`.

## `storage_status`

| Value | Meaning | Example |
| --- | --- | --- |
| `stored` | Storage has this exact content (uploaded now, or it was already there). | `upload --yes` copied a new file. |
| `pending` | Not in storage yet, and nothing went wrong. | A dry run, or generate-only run before upload. |
| `failed` | Upload or generation failed, or the file was not ready to upload. See `storage_note`. | `ffmpeg` failed; file changed but was not uploaded. |
| `not-checked` | This run did not look at storage for the file. | A generate-only run for a missing-text row. |

`storage_note` holds the reason for a failure (for example `ffmpeg failed`, `generation failed`, or
the upload error) and is empty in every other case.

`speakr2 verify` updates the manifest for the files it checks: it sets `storage_status` to
`stored` when the file answers at its public URL and matches the local file, and to `failed` with
a `storage_note` otherwise. Matching uses the response ETag when it is a plain MD5, otherwise the
reported size. Files outside the verify scope keep their previous status.

## Examples

```json
{"path": "audio/en/a.mp3", "generate_status": "new", "storage_status": "stored", "storage_note": ""}
{"path": "audio/en/b.mp3", "generate_status": "changed", "storage_status": "pending", "storage_note": ""}
{"path": "audio/en/c.mp3", "generate_status": "unchanged", "storage_status": "stored", "storage_note": ""}
{"path": "audio/es/d.mp3", "generate_status": "missing-text", "storage_status": "not-checked", "storage_note": ""}
{"path": "audio/en/e.mp3", "generate_status": "new", "storage_status": "failed", "storage_note": "ffmpeg failed"}
{"path": "audio/en/old.mp3", "generate_status": "orphan", "storage_status": "stored", "storage_note": ""}
```

Notes:
- `upload` without `--yes` is a dry run; it does not change storage. Files that would be uploaded
  are `pending`.
- Orphan rows have no row id/lang/recipe and may have only `path`, `public_url`, and the two
  status fields.
