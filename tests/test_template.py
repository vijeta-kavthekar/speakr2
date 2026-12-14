from __future__ import annotations

import pytest

from speakr2.template import Placeholder, TemplateError, parse, placeholders, render, slug


def test_parse() -> None:
    assert parse("audio/{lang}/{Topic|slug}/l{Level}.mp3") == [
        "audio/",
        Placeholder("lang"),
        "/",
        Placeholder("Topic", "slug"),
        "/l",
        Placeholder("Level"),
        ".mp3",
    ]


def test_column_names_with_spaces() -> None:
    assert placeholders("{Fun Fact}") == [Placeholder("Fun Fact")]


def test_escaped_braces() -> None:
    assert render("{{literal}} {x}", {"x": 1}) == "{literal} 1"


@pytest.mark.parametrize("bad", ["{open", "close}", "{}", "{a|nope}"])
def test_bad_templates(bad: str) -> None:
    with pytest.raises(TemplateError):
        parse(bad)


def test_render_path() -> None:
    values = {"lang": "hi", "Topic": "Big Cats & Dogs", "Level": 1.0, "ID": "q-104", "think": 3}
    path = render("audio/{lang}/{Topic|slug}/l{Level}/{ID}-t{think}.mp3", values)
    assert path == "audio/hi/big-cats-dogs/l1/q-104-t3.mp3"


def test_render_missing_value() -> None:
    with pytest.raises(TemplateError, match=r"no value for \{Answer\}"):
        render("{Answer}", {})


def test_render_keeps_unicode() -> None:
    assert render("{Question}", {"Question": "बिल्ली क्या खाती है?"}) == "बिल्ली क्या खाती है?"


def test_slug() -> None:
    assert slug("Árboles y Plantas") == "arboles-y-plantas"
    with pytest.raises(TemplateError):
        slug("जानवर")
