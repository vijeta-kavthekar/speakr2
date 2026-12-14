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
