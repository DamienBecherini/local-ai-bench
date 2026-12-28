"""What the person reads, per language: one JSON file per language in localbench/lang/.

Only the messages change with the language. What is sent to the model is the same for everybody, so that
two results can be compared whatever the language of the person.
"""
from __future__ import annotations

import json
import locale
import os
from pathlib import Path

FOLDER = Path(__file__).parent / "lang"


def languages() -> list[str]:
    return sorted(path.stem for path in FOLDER.glob("*.json"))


def load(code: str) -> dict:
    return json.loads((FOLDER / f"{code}.json").read_text(encoding="utf-8"))


def system_language() -> str:
    try:
        code = (locale.getlocale()[0] or os.environ.get("LANG") or "").lower()
    except ValueError:
        code = ""
    return code[:2] if code[:2] in languages() else "en"


def printable(text: object, most: int = 300) -> str:
    """A text that comes from a model, a file name or a settings file, safe to print: on one line, cut, and
    without the characters that drive a terminal (colours, moves of the cursor, a new title for the window)."""
    cleaned = "".join(letter if letter.isprintable() else " " for letter in str(text)[:most * 4])
    return " ".join(cleaned.split())[:most].rstrip()


def decimal(value: float, words: dict) -> str:
    return f"{value:.1f}".replace(".", words["decimal"])


def thousands(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def duration(seconds: float, words: dict) -> str:
    if seconds < 90:
        return words["seconds"].format(value=decimal(seconds, words))
    return words["minutes"].format(minutes=int(seconds // 60), seconds=int(seconds % 60))
