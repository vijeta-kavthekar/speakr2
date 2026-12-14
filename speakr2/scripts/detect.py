"""Which writing system a text uses, and which language a name or a text points to.

Everything here is a heuristic for ``inspect`` and ``validate``: good at telling
Devanagari from Latin, rough at telling English from Spanish, and never the only
thing a person relies on.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

__all__ = [
    "LANGUAGES",
    "Language",
    "dominant_script",
    "expected_script",
    "guess_language",
    "language_code",
    "script_counts",
]


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    script: str
    native: str = ""


# Common languages, so that "Hindi", "हिन्दी" and "hi" all point to the same code.
_LANGS = [
    Language("ar", "Arabic", "Arabic", "العربية"),
    Language("bn", "Bengali", "Bengali", "বাংলা"),
    Language("de", "German", "Latin", "Deutsch"),
    Language("el", "Greek", "Greek", "Ελληνικά"),
    Language("en", "English", "Latin"),
    Language("es", "Spanish", "Latin", "Español"),
    Language("fa", "Persian", "Arabic", "فارسی"),
    Language("fr", "French", "Latin", "Français"),
    Language("gu", "Gujarati", "Gujarati", "ગુજરાતી"),
    Language("he", "Hebrew", "Hebrew", "עברית"),
    Language("hi", "Hindi", "Devanagari", "हिन्दी"),
    Language("id", "Indonesian", "Latin", "Bahasa Indonesia"),
    Language("it", "Italian", "Latin", "Italiano"),
    Language("ja", "Japanese", "Japanese", "日本語"),
    Language("kn", "Kannada", "Kannada", "ಕನ್ನಡ"),
    Language("ko", "Korean", "Hangul", "한국어"),
    Language("ml", "Malayalam", "Malayalam", "മലയാളം"),
    Language("mr", "Marathi", "Devanagari", "मराठी"),
    Language("ne", "Nepali", "Devanagari", "नेपाली"),
    Language("nl", "Dutch", "Latin", "Nederlands"),
    Language("pa", "Punjabi", "Gurmukhi", "ਪੰਜਾਬੀ"),
    Language("pl", "Polish", "Latin", "Polski"),
    Language("pt", "Portuguese", "Latin", "Português"),
    Language("ru", "Russian", "Cyrillic", "Русский"),
    Language("sv", "Swedish", "Latin", "Svenska"),
    Language("sw", "Swahili", "Latin", "Kiswahili"),
    Language("ta", "Tamil", "Tamil", "தமிழ்"),
    Language("te", "Telugu", "Telugu", "తెలుగు"),
    Language("th", "Thai", "Thai", "ไทย"),
    Language("tr", "Turkish", "Latin", "Türkçe"),
    Language("uk", "Ukrainian", "Cyrillic", "Українська"),
    Language("ur", "Urdu", "Arabic", "اردو"),
    Language("vi", "Vietnamese", "Latin", "Tiếng Việt"),
    Language("zh", "Chinese", "Han", "中文"),
]
LANGUAGES: dict[str, Language] = {lang.code: lang for lang in _LANGS}

_ALIASES: dict[str, str] = {}
for _lang in _LANGS:
    for _alias in (_lang.code, _lang.name, _lang.native):
        if _alias:
            _ALIASES[_alias.casefold()] = _lang.code
_ALIASES.update({"hindī": "hi", "hindi (india)": "hi", "castellano": "es", "espanol": "es"})
_ALIASES.update({"english (uk)": "en", "english (us)": "en", "en-gb": "en", "en-us": "en"})

_CODE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})*$")


def language_code(label: str, known: Iterable[str] = ()) -> str | None:
    """The language code a label names, or ``None``.

    ``label`` may be a code (``hi``), an English name (``Hindi``) or a native
    name (``हिन्दी``). Codes in ``known``, such as those in a config, always
    match even if this module does not list them.
    """
    key = label.strip().casefold()
    if not key:
        return None
    for code in known:
        if key == code.casefold():
            return code
    if key in _ALIASES:
        return _ALIASES[key]
    base = key.split("-", 1)[0]
    if _CODE.match(key) and base in LANGUAGES:
        return key if "-" in key else base
    return None


def expected_script(code: str) -> str | None:
    """The script a language is normally written in, such as ``Devanagari`` for ``hi``."""
    lang = LANGUAGES.get(code.split("-", 1)[0].casefold())
    return lang.script if lang else None


# ---------------------------------------------------------------- scripts

_SCRIPT_PREFIXES = {
    "LATIN": "Latin",
    "DEVANAGARI": "Devanagari",
    "BENGALI": "Bengali",
    "GURMUKHI": "Gurmukhi",
    "GUJARATI": "Gujarati",
    "TAMIL": "Tamil",
    "TELUGU": "Telugu",
    "KANNADA": "Kannada",
    "MALAYALAM": "Malayalam",
    "ARABIC": "Arabic",
    "HEBREW": "Hebrew",
    "CYRILLIC": "Cyrillic",
    "GREEK": "Greek",
    "THAI": "Thai",
    "HANGUL": "Hangul",
    "HIRAGANA": "Japanese",
    "KATAKANA": "Japanese",
    "CJK": "Han",
}


def _script_of(char: str) -> str | None:
    if not char.isalpha() and unicodedata.category(char) not in ("Mn", "Mc"):
        return None
    try:
        name = unicodedata.name(char)
    except ValueError:
        return None
    first = name.split(" ", 1)[0]
    if first == "COMBINING":
        return None  # accents belong to the letter before them
    return _SCRIPT_PREFIXES.get(first, "Other")


def script_counts(text: str) -> Counter[str]:
    """How many letters of each script a text holds. Digits, spaces and punctuation are ignored."""
    counts: Counter[str] = Counter()
    for char in text:
        script = _script_of(char)
        if script:
            counts[script] += 1
    return counts


def dominant_script(texts: Iterable[str]) -> str | None:
    """The script most letters across ``texts`` are written in."""
    total: Counter[str] = Counter()
    for text in texts:
        total.update(script_counts(text))
    if not total:
        return None
    return total.most_common(1)[0][0]


# ---------------------------------------------------------------- Latin-script languages

_WORDS = {
    "en": {
        "the", "is", "and", "of", "a", "to", "in", "what", "which", "how", "it", "you",
        "are", "does", "do", "this", "that", "with", "for", "on", "can", "its", "has",
    },
    "es": {
        "el", "la", "los", "las", "de", "que", "y", "es", "un", "una", "en", "por",
        "con", "qué", "cuál", "cómo", "del", "se", "su", "al", "lo", "para", "son",
    },
    "fr": {
        "le", "la", "les", "de", "des", "et", "est", "un", "une", "en", "du", "que",
        "quel", "quelle", "qui", "dans", "pour", "avec", "il", "elle", "sont", "au",
    },
}  # fmt: skip
_MARKS = {"es": set("ñ¿¡"), "fr": set("çœêèëîïûù")}
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def guess_language(texts: Iterable[str]) -> tuple[str | None, float]:
    """A guess at the language of some sample texts, with a rough confidence from 0 to 1.

    Non-Latin scripts map straight to their most common language (Devanagari to
    Hindi, so Marathi needs a person to say so). Latin text is scored on common
    short words and special letters for English, Spanish and French.
    """
    samples = [t for t in texts if t and t.strip()]
    script = dominant_script(samples)
    if script is None:
        return None, 0.0
    if script != "Latin":
        for lang in _LANGS:
            if lang.script == script:
                return lang.code, 0.6
        return None, 0.0
    scores: Counter[str] = Counter()
    for text in samples:
        lowered = text.casefold()
        for word in _WORD.findall(lowered):
            for code, words in _WORDS.items():
                if word in words:
                    scores[code] += 1
        for code, marks in _MARKS.items():
            scores[code] += 2 * sum(lowered.count(m) for m in marks)
    if not scores:
        return None, 0.0
    (best, top), *rest = scores.most_common()
    runner_up = rest[0][1] if rest else 0
    confidence = (top - runner_up) / top if top else 0.0
    return best, round(min(confidence, 0.95), 2)
