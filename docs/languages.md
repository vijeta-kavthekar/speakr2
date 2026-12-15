# Adding a language

Speakr2 has no language list in code: a language exists when the config names it and the
engine has a voice for it. English, Hindi and Spanish are covered by the end-to-end tests.
This page adds French as a worked example and notes what still needs care.

## 1. Add the language to the config

The example quiz already has three languages. Add a fourth block under `languages`:

```yaml
languages:
  en:
    engine: kokoro
    voice: bf_emma
    speed: 0.92
  hi:
    engine: kokoro
    voice: hf_alpha
  es:
    engine: kokoro
    voice: ef_dora
  fr:
    engine: kokoro
    voice: ff_siwis
    speed: 0.95
    lexicon: lexicons/fr.txt
```

The key is the language code used everywhere else: in `manifest.json`, in `{lang}` in recipe
paths, and in the `Language` column for the long layout. Kokoro's French voice is `ff_siwis`.
Run `speakr2 voices -c examples/quiz/quiz.yaml` to list every voice of the configured engines.

Recipe paths that already contain `{lang}` need no change, so this alone makes files under
`audio/fr/...`.

## 2. Add the text

In the wide layout, add matching columns with the language code in brackets, for the example:

`Question (fr)`, `Answer (fr)`, `Fact (fr)`

The column names must match the columns used by your recipe's `say` steps (`{Question}`
resolves to `Question (fr)` for French). Fill every row you want spoken in French. A row with
no French text at all is skipped for French only and reported as `missing-text`, so you can
ship French when it is ready without touching the other languages.

The long layout instead adds rows with `Language` set to `fr`. The tab layout adds a tab named
`fr` with the same columns as the other language tabs.

## 3. Add words the voice will not know

Create `lexicons/fr.txt` (any path works; it is relative to the config) with one entry per
line:

```text
# Names and unusual words the voice should know about
Zanzibar
Ngozi = n-goh-zee
Paris = pa-ree
```

`validate` checks French text for words it thinks the voice will mispronounce. Add those words
to the list, or give a respelling after `=`. See the
[configuration reference](config.md#languages) for the setting.

## 4. Validate, preview and listen

```sh
speakr2 validate -c examples/quiz/quiz.yaml --lang fr
speakr2 generate -c examples/quiz/quiz.yaml --sample 1 --lang fr
```

The preview lands in `examples/quiz/out/quiz-example/preview/audio/fr/...`. Listen before
making the full set. If a word sounds wrong, change its entry in the lexicon; the spoken-line
cache keys include the lexicon, so only affected lines are spoken again.

When it sounds right:

```sh
speakr2 generate -c examples/quiz/quiz.yaml --lang fr
```

## What is tested and what is not

- English (`bf_emma`), Hindi (`hf_alpha`) and Spanish (`ef_dora`) are exercised end-to-end.
  Hindi is checked for Devanagari text and the Hindi voice.
- French (`ff_siwis`) is a valid Kokoro voice and works by config alone, but no end-to-end
  test generates French audio, so listen to a preview first.
- Other Kokoro voices follow the same rule: the prefix letter selects the voice's language
  (`a`/`b` English, `e` Spanish, `f` French, `h` Hindi, `i` Italian, `j` Japanese, `p` Brazilian
  Portuguese, `z` Chinese). The full list is in `speakr2/engines/kokoro.py`.
- Translation is out of scope. Speakr2 speaks the text in your table for that language; you
  supply it.
- Script checks are built in for the tested languages, including Devanagari for Hindi. For a
  new language, review `validate` output and add unusual words to its lexicon.
