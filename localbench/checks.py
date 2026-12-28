"""Checks by program: is an expected value in the answer of the model?

Free of charge, and the same for everybody: two results checked here can be compared. Each kind of value
has one function, listed in CHECKERS; a data file names the kind ("amount", "date"...), so a new kind is
a function and a line.

A check says whether the right value is in the answer. It does not see a wrong value written next to it.
"""
from __future__ import annotations

import re
import unicodedata

MONTHS = {  # written without accents; French and English, with the usual abbreviations
    1: ("janvier", "janv", "january", "jan"), 2: ("fevrier", "fevr", "fev", "february", "feb"),
    3: ("mars", "march", "mar"), 4: ("avril", "avr", "april", "apr"), 5: ("mai", "may"),
    6: ("juin", "june", "jun"), 7: ("juillet", "juil", "july", "jul"), 8: ("aout", "august", "aug"),
    9: ("septembre", "sept", "september", "sep"), 10: ("octobre", "october", "oct"),
    11: ("novembre", "november", "nov"), 12: ("decembre", "december", "dec")}
MONTH_NUMBER = {name: number for number, names in MONTHS.items() for name in names}
MONTH_NAME = "(" + "|".join(sorted(MONTH_NUMBER, key=len, reverse=True)) + r")\b"


def plain(text: str) -> str:
    """Lower case, no accents, no Markdown emphasis, ordinary spaces: what is left to compare."""
    text = text.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2019", "'")
    text = re.sub(r"[*`]", "", text)
    text = "".join(letter for letter in unicodedata.normalize("NFD", text) if unicodedata.category(letter) != "Mn")
    return re.sub(r"\s+", " ", text.lower()).strip()


def readings(piece: str) -> list[float]:
    """The values a run of digits, points and commas can stand for: 1,240 is 1.24 in France and 1240 in England."""
    marks = [letter for letter in piece if letter in ".,"]
    if not marks:
        return [float(piece)]
    if len(set(marks)) == 2:  # 1.240,50 or 1,240.50: the last mark is the decimal one
        last = marks[-1]
        if marks.count(last) > 1:
            return []
        return [float(piece.replace("," if last == "." else ".", "").replace(last, "."))]
    groups = re.split(r"[.,]", piece)
    if len(marks) > 1:  # 1.240.000, or a date such as 14.11.2026
        if all(len(group) == 3 for group in groups[1:]) and len(groups[0]) <= 3:
            return [float("".join(groups))]
        return [float(group) for group in groups if group]
    head, tail = groups
    values = [float(f"{head}.{tail}")]
    if len(tail) == 3 and 1 <= len(head) <= 3 and head != "0":
        values.append(float(head + tail))
    return values


def numbers(text: str) -> set[float]:
    """Every number of a text, whatever the way it is written: 2 415,29 or 2,415.29 or 2415.29."""
    found: set[float] = set()
    for token in re.findall(r"\d+(?:[ .,]\d+)*", text):
        if re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?", token):
            found.update(readings(token.replace(" ", "")))
        for piece in token.split(" "):
            found.update(readings(piece))
    return found


def dates(text: str) -> set[tuple[int | None, int, int]]:
    """Every date of a text as (year or None, month, day): 14 novembre 2026, November 14, 2026, 14/11/2026, 2026-11-14."""
    found = set()

    def add(year, month, day):
        year = None if year in (None, "") else int(year) + (2000 if len(str(year)) == 2 else 0)
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            found.add((year, int(month), int(day)))

    for year, month, day in re.findall(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        add(year, month, day)
    for first, second, year in re.findall(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4}|\d{2})\b", text):
        add(year, second, first)
        add(year, first, second)  # the American order
    for first, second in re.findall(r"\b(\d{1,2})/(\d{1,2})\b", text):
        add(None, second, first)
        add(None, first, second)
    for day, month, year in re.findall(r"\b(\d{1,2})(?:er|st|nd|rd|th)?\s+(?:de\s+|of\s+)?" + MONTH_NAME + r"\.?(?:,?\s+(\d{4}))?", text):
        add(year, MONTH_NUMBER[month], day)
    for month, day, year in re.findall(r"\b" + MONTH_NAME + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?", text):
        add(year, MONTH_NUMBER[month], day)
    return found


def has_text(answer: str, value: str) -> bool:
    return plain(value) in answer


def has_number(answer: str, value: float) -> bool:
    return any(abs(number - value) < 0.005 for number in numbers(answer))


def has_date(answer: str, value: str) -> bool:
    """value: "2026-11-14"."""
    return tuple(int(part) for part in value.split("-")) in dates(answer)


def has_day(answer: str, value: str) -> bool:
    """A day of the year, whatever the year: value "01-19" for 19 January."""
    month, day = (int(part) for part in value.split("-"))
    return any((found_month, found_day) == (month, day) for _, found_month, found_day in dates(answer))


def has_month(answer: str, value: int) -> bool:
    return any(MONTH_NUMBER[name] == value for name in re.findall(r"\b" + MONTH_NAME, answer))


def has_time(answer: str, value: str) -> bool:
    """value: "09:15"; found as 9 h 15, 9h15, 09:15."""
    hour, minute = (int(part) for part in value.split(":"))
    return (hour, minute) in {(int(h), int(m)) for h, m in re.findall(r"\b(\d{1,2})\s?(?:h|:)\s?(\d{2})\b", answer)}


CHECKERS = {"text": has_text, "amount": has_number, "number": has_number, "date": has_date, "day": has_day,
            "month": has_month, "time": has_time}


def missing(answer: str, expected: list[dict]) -> list[dict]:
    """The expected values that are not in the answer. Each one: {"kind": ..., "value": ...}."""
    text = plain(answer)
    return [item for item in expected if not CHECKERS[item["kind"]](text, item["value"])]
