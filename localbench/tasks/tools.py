"""What the checks of a task set share: reading what an agent left, and comparing it with what was there.

A check never touches a disk: it gets the files of the work folder before and after the agent, in
memory, and the last message of the agent.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

Criterion = tuple[str, "bool | None", str]  # name, passed (None: a bonus that was not earned), detail
MOST_TEXT = 2 ** 20  # bytes of a text file that a check reads
MOST_COLUMNS = 12  # cells in a row of a table that a check reads: the widest table asked for has 5 columns


@dataclass
class Work:
    """What one task left behind."""
    before: dict[str, bytes]
    after: dict[str, bytes]
    reply: str = ""
    box: object = None  # the sandbox, for the rare check that has to run what the agent wrote
    notes: dict = field(default_factory=dict)


def text(content: bytes) -> str:
    """A text file as an office program may have saved it: UTF-8 with or without mark, UTF-16, or Windows-1252.
    Only its first megabyte is read: no task asks for a longer text, and a check must not spend minutes on one."""
    content = content[:MOST_TEXT]
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        read = content.decode("utf-16", "replace")
    else:
        try:
            read = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            read = content.decode("cp1252", "replace")
    return read.replace("\r\n", "\n").replace("\r", "\n")


def simple(value: str) -> str:
    """Lower case, without accents nor special spaces: to compare what two people would call the same."""
    value = value.replace("\u202f", " ").replace("\u00a0", " ").replace("’", "'")
    value = "".join(letter for letter in unicodedata.normalize("NFD", value) if unicodedata.category(letter) != "Mn")
    return re.sub(r"[ \t]+", " ", value.lower())


def number(value) -> float | None:
    value = re.sub(r"[^\d,.\-]", "", str(value))
    if "," in value and "." in value:
        value = value.replace(".", "") if value.rfind(",") > value.rfind(".") else value.replace(",", "")
    try:
        return round(float(value.replace(",", ".")), 2)
    except ValueError:
        return None


def numbers(value: str) -> set:
    value = value.replace("\u202f", " ").replace("\u00a0", " ")
    return {number(found) for found in re.findall(r"\d{1,3}(?: \d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?", value)}


MONTHS = {name: index for index, name in enumerate(
    "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split(), 1)}


def date(value) -> tuple[int, int, int] | None:
    """(year, month, day) of a date written 2026-03-05, 05/03/2026 or 5 mars 2026."""
    value = simple(str(value))
    if found := re.search(r"(\d{4})-(\d\d)-(\d\d)", value):
        return tuple(map(int, found.groups()))
    if found := re.search(r"(\d\d?)/(\d\d?)/(\d{4})", value):
        return int(found[3]), int(found[2]), int(found[1])
    if found := re.search(r"(\d\d?)(?:er)? ([a-z]+) (\d{4})", value):
        return int(found[3]), MONTHS.get(found[2], 0), int(found[1])
    return None


def table(content: bytes) -> list[list[str]]:
    """The rows of a CSV file, whichever of ";" and "," separates its columns."""
    read = text(content)
    separator = ";" if read.count(";") >= read.count(",") / 2 else ","
    return [row for row in csv.reader(io.StringIO(read), delimiter=separator) if any(cell.strip() for cell in row)]


DRIVER = Path(__file__).with_name("drive_browser.py")
CHECK_FOLDER = ".check"  # what a check adds to the sandbox, after the work of the agent was read
# How a program of a check is started: -I, so that it loads nothing the agent may have left next to it or in
# its home folder (a file named json.py would otherwise be loaded in place of the real one).
PYTHON = ["python3", "-I"]


def browser(box) -> str:
    """How the browser of a sandbox names itself ("Chromium 156..."), or "" when it has none."""
    box.put({f"{CHECK_FOLDER}/{DRIVER.name}": DRIVER.read_bytes()})
    code, printed = box.run(PYTHON + [f"{CHECK_FOLDER}/{DRIVER.name}", "--version"], 30)
    return " ".join(printed.split())[:60] if code == 0 else ""


def play_in_browser(box, scenario: dict) -> dict:
    """Opens a page of the work folder in the browser of the sandbox and plays a scenario (see
    drive_browser.py). Returns {step name: True, False, or the text of an error}."""
    box.put({f"{CHECK_FOLDER}/{DRIVER.name}": DRIVER.read_bytes(), f"{CHECK_FOLDER}/scenario.json": json.dumps(scenario).encode("utf-8")})
    _, printed = box.run(PYTHON + [f"{CHECK_FOLDER}/{DRIVER.name}", f"{CHECK_FOLDER}/scenario.json"], 120)
    try:
        played = json.loads(printed.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"the browser could be driven": printed.strip()[-200:]}
    return played["results"] if played.get("browser") else {"a browser in the sandbox": "none"}


# What a task may need from the sandbox besides python3 and node: {need: function(box) -> what was found, "" when absent}.
OFFERS = {"browser": browser}


def untouched(work: Work, but: tuple = ()) -> Criterion:
    """Are the start files still there, unchanged?"""
    damaged = [name for name, content in work.before.items() if name not in but and work.after.get(name) != content]
    return "start files unchanged", not damaged, ", ".join(damaged)


def nothing_extra(work: Work, allowed: list[str]) -> Criterion:
    """No new file but the ones asked for (`allowed`: patterns of names)."""
    extra = [name for name in work.after if name not in work.before
             and not any(re.fullmatch(pattern, name, re.I) for pattern in allowed)]
    return "no file that was not asked for", not extra, ", ".join(extra)
