from __future__ import annotations

import pytest

from speakr2.scripts.detect import (
    dominant_script,
    expected_script,
    guess_language,
    language_code,
    script_counts,
)


@pytest.mark.parametrize(
    ("label", "code"),
    [
        ("hi", "hi"),
        ("HI", "hi"),
        ("Hindi", "hi"),
        ("हिन्दी", "hi"),
        ("Español", "es"),
        ("spanish", "es"),
        ("English (UK)", "en"),
        ("fr", "fr"),
        ("pt-BR", "pt-br"),
        ("Status", None),
        ("", None),
        ("xx", None),
    ],
)
def test_language_code(label: str, code: str | None) -> None:
    assert language_code(label) == code


def test_language_code_prefers_known_codes() -> None:
    assert language_code("PT-BR", ["pt-BR"]) == "pt-BR"
    assert language_code("tlh", ["tlh"]) == "tlh"


def test_scripts() -> None:
    assert script_counts("दूध 2 milk!") == {"Devanagari": 3, "Latin": 4}
    assert dominant_script(["बिल्ली क्या पीना पसंद करती है?"]) == "Devanagari"
    assert dominant_script(["¿Qué le gusta beber a un gato?"]) == "Latin"
    assert dominant_script(["123", "..."]) is None
    # Vowel signs count as Devanagari, not as unknown symbols.
    assert set(script_counts("कि")) == {"Devanagari"}


def test_expected_script() -> None:
    assert expected_script("hi") == "Devanagari"
    assert expected_script("es") == "Latin"
    assert expected_script("en-gb") == "Latin"
    assert expected_script("tlh") is None


def test_guess_language() -> None:
    assert guess_language(["What does a cat like to drink?", "The moon is bright."])[0] == "en"
    assert (
        guess_language(["¿Qué le gusta beber a un gato?", "Las arañas no son insectos."])[0] == "es"
    )
    assert guess_language(["Quel est le nom de la rivière?"])[0] == "fr"
    assert guess_language(["नदी चौड़ी है।"])[0] == "hi"
    assert guess_language([]) == (None, 0.0)
