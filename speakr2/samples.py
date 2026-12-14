"""The same 5 sample lines in every language, for a fluent speaker to approve a voice.

The lines cover a greeting, a plural possessive, a question, a rare name and an
instruction. They are translations of one another, so voices can be compared
line by line. Add a language by adding its 5 lines here.
"""

from __future__ import annotations

__all__ = ["SAMPLE_LINES"]

SAMPLE_LINES: dict[str, list[str]] = {
    "en": [
        "Good morning! Today we will learn about animals, plants and the sky.",
        "The astronauts' footprints will stay on the Moon for millions of years.",
        "Did you know that an octopus has three hearts?",
        "Our guide, Ngozi Okafor, will read the next question slowly and clearly.",
        "Think carefully, then say your answer out loud. Well done!",
    ],
    "hi": [
        "सुप्रभात! आज हम जानवरों, पौधों और आसमान के बारे में सीखेंगे।",
        "अंतरिक्ष यात्रियों के पैरों के निशान लाखों सालों तक चाँद पर बने रहेंगे।",
        "क्या आप जानते हैं कि ऑक्टोपस के तीन दिल होते हैं?",
        "हमारी गाइड, न्गोज़ी ओकाफ़ोर, अगला सवाल धीरे और साफ़ पढ़ेंगी।",
        "ध्यान से सोचिए, फिर अपना जवाब ज़ोर से बोलिए। बहुत बढ़िया!",
    ],
    "es": [
        "¡Buenos días! Hoy vamos a aprender sobre los animales, las plantas y el cielo.",
        "Las huellas de los astronautas permanecerán en la Luna durante millones de años.",
        "¿Sabías que un pulpo tiene tres corazones?",
        "Nuestra guía, Ngozi Okafor, leerá la siguiente pregunta despacio y con claridad.",
        "Piensa con cuidado y luego di tu respuesta en voz alta. ¡Muy bien!",
    ],
    "fr": [
        "Bonjour ! Aujourd'hui, nous allons découvrir les animaux, les plantes et le ciel.",
        "Les traces de pas des astronautes resteront sur la Lune pendant des millions d'années.",
        "Savais-tu qu'une pieuvre a trois cœurs ?",
        "Notre guide, Ngozi Okafor, lira la question suivante lentement et clairement.",
        "Réfléchis bien, puis dis ta réponse à voix haute. Bravo !",
    ],
}
