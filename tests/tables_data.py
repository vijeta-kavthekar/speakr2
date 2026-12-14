"""Invented example tables, written to disk by tests in every supported shape."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

# A small spoken quiz in English, Hindi and Spanish (wide layout).
QUIZ_HEADER = [
    "ID", "Topic", "Level", "Status",
    "Question (en)", "Question (hi)", "Question (es)",
    "Answer (en)", "Answer (hi)", "Answer (es)",
    "Fact (en)", "Fact (hi)", "Fact (es)",
]  # fmt: skip
QUIZ_ROWS: list[list[Any]] = [
    [
        "q-101", "Animals", 1, "Ready",
        "What does a cat like to drink?", "बिल्ली क्या पीना पसंद करती है?",
        "¿Qué le gusta beber a un gato?",
        "Milk", "दूध", "Leche",
        "Cats can sleep for most of the day.", "बिल्लियाँ दिन का ज़्यादातर समय सो सकती हैं।",
        "Los gatos pueden dormir casi todo el día.",
    ],
    [
        "q-102", "Animals", 1, "Ready",
        "Which animal has a long trunk?", "किस जानवर की लंबी सूंड होती है?",
        "¿Qué animal tiene una trompa larga?",
        "An elephant", "हाथी", "El elefante",
        "An elephant uses its trunk to drink water.", "हाथी अपनी सूंड से पानी पीता है।",
        "El elefante usa su trompa para beber agua.",
    ],
    [
        "q-103", "Animals", 2, "Ready",
        "How many legs does a spider have?", "मकड़ी के कितने पैर होते हैं?",
        "¿Cuántas patas tiene una araña?",
        "Eight", "आठ", "Ocho",
        "Spiders are not insects.", "मकड़ियाँ कीड़े नहीं होतीं।", "Las arañas no son insectos.",
    ],
    [
        "q-104", "Plants", 1, "Ready",
        "What do plants need from the sun?", "पौधों को सूरज से क्या चाहिए?",
        "¿Qué necesitan las plantas del sol?",
        "Light", "रोशनी", "Luz",
        "Plants turn light into food.", "पौधे रोशनी से भोजन बनाते हैं।", None,
    ],
    [
        "q-105", "Plants", 1, "Needs change",
        "What colour are most leaves?", "ज़्यादातर पत्ते किस रंग के होते हैं?",
        "¿De qué color son casi todas las hojas?",
        "Green", "हरा", "Verde",
        "Leaves are green because of chlorophyll.", "पत्ते क्लोरोफ़िल की वजह से हरे होते हैं।",
        "Las hojas son verdes por la clorofila.",
    ],
]  # fmt: skip

# Travel phrases in English and Spanish (long layout, language names not codes).
PHRASE_ROWS: list[dict[str, str]] = [
    {"Key": "p-1", "Language": "English", "Category": "Greetings", "Phrase": "Good morning, how are you?"},
    {"Key": "p-1", "Language": "Spanish", "Category": "Greetings", "Phrase": "Buenos días, ¿cómo estás?"},
    {"Key": "p-2", "Language": "English", "Category": "Greetings", "Phrase": "Nice to meet you."},
    {"Key": "p-2", "Language": "Spanish", "Category": "Greetings", "Phrase": "Mucho gusto."},
    {"Key": "p-3", "Language": "English", "Category": "Travel", "Phrase": "Where is the train station?"},
    {"Key": "p-3", "Language": "Spanish", "Category": "Travel", "Phrase": "¿Dónde está la estación de tren?"},
    {"Key": "p-4", "Language": "English", "Category": "Travel", "Phrase": "A ticket for the bus, please."},
    {"Key": "p-4", "Language": "Spanish", "Category": "Travel", "Phrase": "Un billete para el autobús, por favor."},
]  # fmt: skip

# A word list with one tab per language.
WORD_TABS: dict[str, list[list[Any]]] = {
    "en": [["ID", "Word", "Sentence"], ["w-1", "river", "The river is wide."], ["w-2", "moon", "The moon is bright."]],
    "hi": [["ID", "Word", "Sentence"], ["w-1", "नदी", "नदी चौड़ी है।"], ["w-2", "चाँद", "चाँद चमकीला है।"]],
}  # fmt: skip


def write_xlsx(path: Path, tabs: dict[str, list[list[Any]]]) -> Path:
    from openpyxl import Workbook

    workbook = Workbook()
    first = True
    for title, rows in tabs.items():
        ws = workbook.active if first else workbook.create_sheet()
        assert ws is not None
        ws.title = title
        first = False
        for row in rows:
            ws.append(row)
    workbook.save(path)
    return path


def complete_quiz_rows() -> list[list[Any]]:
    """The quiz rows with every cell filled, so the example validates with no errors."""
    rows = [list(row) for row in QUIZ_ROWS]
    rows[3][QUIZ_HEADER.index("Fact (es)")] = "Las plantas convierten la luz en alimento."
    return rows


def write_quiz_xlsx(path: Path, rows: list[list[Any]] | None = None) -> Path:
    rows = QUIZ_ROWS if rows is None else rows
    intro = [["ID", "Line (en)", "Line (hi)", "Line (es)"], ["welcome", "Welcome to the quiz!", "क्विज़ में आपका स्वागत है!", "¡Bienvenidos al concurso!"]]  # fmt: skip
    return write_xlsx(path, {"Questions": [QUIZ_HEADER, *rows], "Intro": intro})


def write_phrases_csv(path: Path) -> Path:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(PHRASE_ROWS[0]))
        writer.writeheader()
        writer.writerows(PHRASE_ROWS)
    return path


def write_quiz_json(path: Path) -> Path:
    items = [dict(zip(QUIZ_HEADER, row, strict=True)) for row in QUIZ_ROWS]
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
