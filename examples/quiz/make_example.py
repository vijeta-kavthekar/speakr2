#!/usr/bin/env python3
"""Make the example quiz: quiz.xlsx and the sound effects the config names.

The data is invented. Run this script from anywhere; it writes next to itself unless
``--out`` says otherwise. The generated files are committed, so a fresh clone can run
the quick start without this step. Re-run it after editing the rows or sounds.

Licence: Apache 2.0, the same as Speakr2.
"""

from __future__ import annotations

import argparse
import math
import struct
import wave
from pathlib import Path

HEADER = [
    "ID",
    "Topic",
    "Level",
    "Status",
    "Question (en)",
    "Question (hi)",
    "Question (es)",
    "Answer (en)",
    "Answer (hi)",
    "Answer (es)",
    "Fact (en)",
    "Fact (hi)",
    "Fact (es)",
]

# 2 topics x 2 levels x 3 questions = 12 rows, each in English, Hindi and Spanish.
# fmt: off
ROWS = [
    [
        "q-101", "Animals", 1, "Ready",
        "What do bees make?", "मधुमक्खियाँ क्या बनाती हैं?", "¿Qué hacen las abejas?",
        "Honey", "शहद", "Miel",
        "Bees visit flowers to collect nectar.", "मधुमक्खियाँ रस इकट्ठा करने के लिए फूलों के पास जाती हैं।",
        "Las abejas visitan las flores para recoger néctar.",
    ],
    [
        "q-102", "Animals", 1, "Ready",
        "Which animal has a long trunk?", "किस जानवर की लंबी सूंड होती है?", "¿Qué animal tiene una trompa larga?",
        "An elephant", "हाथी", "El elefante",
        "An elephant uses its trunk to pick up food.", "हाथी अपनी सूंड से भोजन उठाता है।",
        "El elefante usa su trompa para recoger comida.",
    ],
    [
        "q-103", "Animals", 1, "Ready",
        "What do cats like to drink?", "बिल्लियाँ क्या पीना पसंद करती हैं?", "¿Qué les gusta beber a los gatos?",
        "Milk", "दूध", "Leche",
        "Cats sleep for most of the day.", "बिल्लियाँ दिन का ज़्यादातर समय सोती हैं।",
        "Los gatos duermen casi todo el día.",
    ],
    [
        "q-104", "Animals", 2, "Ready",
        "How many legs does a spider have?", "मकड़ी के कितने पैर होते हैं?", "¿Cuántas patas tiene una araña?",
        "Eight", "आठ", "Ocho",
        "Spiders are not insects.", "मकड़ियाँ कीड़े नहीं होतीं।", "Las arañas no son insectos.",
    ],
    [
        "q-105", "Animals", 2, "Ready",
        "Which animal runs fastest on land?", "ज़मीन पर सबसे तेज़ कौन सा जानवर दौड़ता है?", "¿Qué animal corre más rápido en tierra?",
        "The cheetah", "चीता", "El guepardo",
        "A cheetah can run faster than a car in a city.", "चीता शहर की कार से भी तेज़ दौड़ सकता है।",
        "Un guepardo puede correr más rápido que un coche en la ciudad.",
    ],
    [
        "q-106", "Animals", 2, "Ready",
        "What do penguins use their wings for?", "पेंगुइन अपने पंखों का उपयोग किस लिए करते हैं?", "¿Para qué usan las alas los pingüinos?",
        "Swimming", "तैरने के लिए", "Para nadar",
        "Penguins cannot fly in the air.", "पेंगुइन हवा में उड़ नहीं सकते।", "Los pingüinos no pueden volar.",
    ],
    [
        "q-107", "Plants", 1, "Ready",
        "What do plants need from the sun?", "पौधों को सूरज से क्या चाहिए?", "¿Qué necesitan las plantas del sol?",
        "Light", "रोशनी", "Luz",
        "Plants turn light into food.", "पौधे रोशनी से भोजन बनाते हैं।", "Las plantas convierten la luz en alimento.",
    ],
    [
        "q-108", "Plants", 1, "Ready",
        "What colour are most leaves?", "ज़्यादातर पत्ते किस रंग के होते हैं?", "¿De qué color son casi todas las hojas?",
        "Green", "हरे", "Verdes",
        "Leaves are green because of chlorophyll.", "पत्ते क्लोरोफ़िल की वजह से हरे होते हैं।",
        "Las hojas son verdes por la clorofila.",
    ],
    [
        "q-109", "Plants", 1, "Ready",
        "What do roots take from the soil?", "जड़ें मिट्टी से क्या लेती हैं?", "¿Qué toman las raíces del suelo?",
        "Water", "पानी", "Agua",
        "Roots hold the plant in place.", "जड़ें पौधे को ज़मीन में मज़बूती से पकड़े रखती हैं।",
        "Las raíces sujetan la planta al suelo.",
    ],
    [
        "q-110", "Plants", 2, "Ready",
        "Which part of a plant makes seeds?", "पौधे का कौन सा हिस्सा बीज बनाता है?", "¿Qué parte de la planta produce semillas?",
        "The flower", "फूल", "La flor",
        "Seeds grow inside the flower.", "बीज फूल के अंदर बनते हैं।", "Las semillas crecen dentro de la flor.",
    ],
    [
        "q-111", "Plants", 2, "Ready",
        "What gas do plants give out?", "पौधे कौन सी गैस छोड़ते हैं?", "¿Qué gas liberan las plantas?",
        "Oxygen", "ऑक्सीजन", "Oxígeno",
        "People and animals breathe oxygen.", "लोग और जानवर ऑक्सीजन लेते हैं।", "Las personas y los animales respiran oxígeno.",
    ],
    [
        "q-112", "Plants", 2, "Ready",
        "Why do some trees lose their leaves in winter?", "कुछ पेड़ सर्दियों में अपने पत्ते क्यों गिराते हैं?", "¿Por qué algunos árboles pierden sus hojas en invierno?",
        "To save water", "पानी बचाने के लिए", "Para ahorrar agua",
        "The tree rests until spring.", "पेड़ वसंत तक आराम करता है।", "El árbol descansa hasta la primavera.",
    ],
]

# fmt: on

SAMPLE_RATE = 24000


def _wav(path: Path, frames: list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(b"".join(struct.pack("<h", frame) for frame in frames))


def _tick(frames: list[int], start: int, amplitude: float) -> None:
    """A short 1000 Hz tick with a soft start and end, so it does not click."""
    length = round(0.04 * SAMPLE_RATE)
    for i in range(length):
        fade = min(1.0, i / 80, (length - i) / 80)
        value = amplitude * fade * math.sin(2 * math.pi * 1000 * i / SAMPLE_RATE)
        frames[start + i] += round(value)


def make_ticks(seconds: int) -> list[int]:
    """A tick at the start of every second, for ``seconds`` seconds."""
    frames = [0] * (seconds * SAMPLE_RATE)
    for second in range(seconds):
        _tick(frames, second * SAMPLE_RATE, 0.25 * 32767)
    return frames


def make_chime() -> list[int]:
    """A soft two-note chime, about half a second long."""
    length = round(0.55 * SAMPLE_RATE)
    frames: list[int] = []
    for i in range(length):
        t = i / SAMPLE_RATE
        note = 660 if t < 0.25 else 880
        fade = min(1.0, i / 240, (length - i) / 2400)
        frames.append(round(0.22 * 32767 * fade * math.sin(2 * math.pi * note * t)))
    return frames


def write_quiz_xlsx(path: Path) -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Questions"
    sheet.append(HEADER)
    for row in ROWS:
        sheet.append(row)
    for column, width in {"A": 8, "B": 12, "C": 8, "D": 12}.items():
        sheet.column_dimensions[column].width = width
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="folder to write into (default: next to this script)",
    )
    args = parser.parse_args()
    out: Path = args.out

    write_quiz_xlsx(out / "quiz.xlsx")
    _wav(out / "sounds" / "ticks-3s.wav", make_ticks(3))
    _wav(out / "sounds" / "ticks-5s.wav", make_ticks(5))
    _wav(out / "sounds" / "ticks-8s.wav", make_ticks(8))
    _wav(out / "sounds" / "chime.wav", make_chime())
    print(f"Wrote quiz.xlsx and 4 sounds to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
