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
  "speakr2": "0.0.1",
  "project": "quiz-demo",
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
      "status": "new",
      "groups": {"Topic": "Animals", "Level": "1"}
    }
  ]
}
```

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
| `status` | string | One of the status values below. |
| `groups` | object | Configured group values for the row (e.g. topic/level). |

## Status values

| Status | Meaning |
| --- | --- |
| `new` | Generated new file (not previously recorded). |
| `changed` | Regenerated because inputs changed. |
| `unchanged` | Generated output is up to date. |
| `uploaded` | File is in storage with matching content (uploaded now or already stored). |
| `failed` | Generation or upload failed / file not ready for upload. |
| `missing-text` | Row has no text for this language (skipped for that language only). |
| `orphan` | A stored object exists but no current row points to it. Speakr2 never deletes orphans. |

Notes:
- `upload` without `--yes` is a dry run; it does not change storage. The manifest/report still
  reflect what would be uploaded.
- Orphan rows have no row id/lang/recipe and may have only `path`, `public_url`, and `status`.
