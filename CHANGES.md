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
