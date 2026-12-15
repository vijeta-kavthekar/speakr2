# Security policy

## Supported versions

Speakr2 is at an early version. Security fixes go to the latest release on `main`; older
versions are not maintained.

| Version | Supported |
| --- | --- |
| latest `0.x` release | yes |
| older releases | no |

## Reporting a vulnerability

Please use GitHub's private reporting: open the repository's **Security** tab and choose
**Report a vulnerability**. This opens a private advisory visible only to the maintainers.

Please include:

- what an attacker could do,
- the version, operating system and command that shows it,
- the smallest config or input that reproduces it, with keys and private text removed,
- any suggested fix.

Do not open a public issue, and do not include storage keys, tokens, personal data or private
audio. If a key may have leaked, revoke it in Cloudflare (or your storage provider) first.

## What to expect

- We aim to acknowledge a report within a few days and to agree a disclosure date with you.
- Fixes are released with a note in [CHANGELOG.md](CHANGELOG.md); the advisory is published
  after the fix.
- Please give us a reasonable chance to fix the problem before disclosing it publicly.

## Scope

In scope: the `speakr2` package, its command line, config loading, spreadsheet readers, generated
paths, upload and verify, and the example files.

Out of scope: vulnerabilities in third-party packages or models (report them upstream), the
security of a user's own bucket or public domain configuration, and text or audio a user chooses
to publish.

## Handling secrets

Speakr2 reads storage credentials only from `SPEAKR2_S3_ENDPOINT`, `SPEAKR2_S3_KEY_ID` and
`SPEAKR2_S3_SECRET` (environment or a git-ignored `.env`). Configs that appear to hold keys are
refused. Error messages blank out known key values. There are no credentials in the repository
or its git history, and model files are never committed.
