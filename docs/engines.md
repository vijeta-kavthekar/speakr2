# Adding a voice engine

A voice engine is one adapter class in `speakr2/engines/`. A config names it with
`engine: <name>` under a language; the runtime underneath can change without touching configs.
Kokoro is the included engine; a fake engine is used by tests.

## The interface

Subclass `speakr2.engines.base.Engine`. Every engine sets `name` and implements three methods:

```python
from speakr2.engines.base import Audio, Engine, Limits, Voice
from speakr2.lexicon import Lexicon


class MyEngine(Engine):
    name = "my-engine"

    @property
    def version(self) -> str:
        # Changes whenever the same text would sound different (new model file, new
        # phoneme rules). It is part of the cache key for generated files.
        return "my-engine-1.2"

    def voices(self) -> list[Voice]:
        return [Voice("my_en", "en", "English voice")]

    def limits(self) -> Limits:
        return Limits(max_chars=180, sample_rate=24000)

    def speak(
        self,
        text: str,
        *,
        lang: str,
        voice: str,
        speed: float,
        lexicon: Lexicon | None,
    ) -> Audio:
        ...
        return Audio(samples, 24000)
```

- `voices()` returns every voice the engine offers. `Voice.id` is what configs write,
  `Voice.lang` is the language code (`"en"`, `"hi"`, `"es"`, ...), and `description` is shown by
  `speakr2 voices`. The default `check_voice` checks the id exists and its `lang` matches the
  config's language (for `pt-BR` it compares with `pt`).
- `limits()` gives `max_chars` and `sample_rate`. Speakr2 calls `speak` with one piece of text
  that fits `max_chars` and expects mono float32 samples in `Audio` at `limits().sample_rate`,
  between -1 and 1. `Engine.say` splits long text at sentence ends, calls `speak` for each
  piece and joins them with a 0.25 s pause, so engines do not need to handle long lines.
- `speak` receives the lexicon for that language. Apply respellings yourself, or let your
  engine's own phonemizer handle the text; `Lexicon` exposes `entries` (`word` → respelling
  or `None`) and a `__contains__` check for words that were listed without a respelling.
- Raise `EngineError` with a clear message when the engine cannot be set up or cannot speak a
  line; Speakr2 stops that file with the message.
- Optional: override `knows_word(lang, word)` returning `True`, `False` or `None` (cannot tell).
  `validate` uses it to check pronunciation of names and unusual words.

## Register it

Engines are registered in `speakr2/engines/__init__.py`:

```python
def _my_engine() -> Engine:
    from speakr2.engines.my_engine import MyEngine

    return MyEngine()


ENGINES: dict[str, Callable[[], Engine]] = {
    "kokoro": _kokoro,
    "fake": _fake,
    "my-engine": _my_engine,
}
```

The factory is lazy, so a heavy dependency is imported only when a config names the engine,
and the instance is made once per process. Then use it in a config:

```yaml
languages:
  en: { engine: my-engine, voice: my_en }
```

## Model files

Do not commit model files. Download them on first use into Speakr2's cache with
`speakr2.cache.fetch(Download(...))`, which takes a URL, a file name, size and SHA-256 and
verifies the download. The cache lives outside the repository; users can move it with
`SPEAKR2_CACHE`. See `speakr2/engines/kokoro.py` for a complete example.

## Tests

Use the `fake` engine in tests that do not need real speech. For a new engine, add unit tests
with its model or network calls mocked: adapter tests that build `Voice`/`Limits`, pass text
and lexicon to `speak`, and return an `Audio` of the right shape and rate. End-to-end tests
must not download models or require network access; see `tests/test_audio.py` for how the fake
engine is swapped into a project.
