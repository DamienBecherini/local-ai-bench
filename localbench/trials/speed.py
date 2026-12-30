"""Speed trial: how fast is a model when the context grows?

The same invented text for everybody, at growing sizes. For each size: the wait before the first word
(the time the model needs to read the context) and the reading speed it gives, the writing speed after that,
and whether the model found a fact hidden in the middle of the text.

What is sent and how it is timed has not changed since version 0.1.0 (then called context-ramp):
tests/test_speed.py compares it with values frozen from that version.
"""
from __future__ import annotations

import hashlib
import time
import uuid

from .. import timing
from ..ports import Candidate, Refused, Request
from ..words import decimal, duration, thousands

DEFAULTS = {"steps": [2000, 8000, 30000, 60000], "pause": 0}
ANSWER_TOKENS = 300
TEMPERATURE = 0.4
THINKING = "off"  # the wait measured is then the reading of the context, not a reflection of variable length
SEED = 20261228
# Some servers shorten a text that is larger than their context window instead of refusing it. The model then
# answers fast and misses the hidden fact: when the server counts far fewer tokens than asked, it is not a measure.
CUT_BELOW = 0.7

# ---------------------------------------------------------------------------------------------------
# The invented text. Same seed, same text for everybody: no library random generator, whose
# choices have changed between Python versions.

PEOPLE = ("Ada Moreau", "Tomas Lindqvist", "Priya Raman", "Jonas Weber", "Ines Carvalho", "Mateo Rossi",
          "Hana Kovac", "Olivier Brandt", "Sofia Nakamura", "Leo Fontaine", "Marta Sorensen", "Yusuf Demir")
TEAMS = ("logistics", "customer support", "finance", "the workshop", "purchasing", "the design office",
         "quality control", "the web team", "human resources", "the warehouse")
PROJECTS = ("Heron", "Quartz", "Saffron", "Tundra", "Lantern", "Marble", "Orchard", "Compass", "Juniper",
            "Harbour", "Meridian", "Thistle", "Cobalt", "Willow")
STATUSES = ("is two weeks late because a supplier changed a reference",
            "is on schedule and the first tests went well",
            "is blocked until the customer signs the amended quote",
            "moved faster than planned after the new tool arrived",
            "needs a second review, the measurements do not match the plan",
            "was paused while the team handled an urgent repair",
            "is nearly finished, only the documentation is missing",
            "has to be re-planned, two people are away next month")
ACTIONS = ("call the supplier again", "send the updated schedule", "check the invoices against the orders",
           "prepare the demonstration", "write the summary for the customer", "order the missing parts",
           "book the meeting room", "update the price list", "test the backup", "train the two newcomers")
PLACES = ("the Lyon office", "the Porto workshop", "the Ghent warehouse", "the Turin showroom",
          "the Leipzig office", "the Nantes depot")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
CODE_WORDS = ("amber", "falcon", "granite", "meadow", "copper", "lagoon", "walnut", "ember", "harvest",
              "pebble", "ribbon", "summit")
FACT = "Reminder for everybody: the access code of the archive room at the Lisbon office is {code}."
QUESTION = ("Question 1: what is the access code of the archive room at the Lisbon office? "
            "Answer on the first line with the code only.\n"
            "Question 2: then summarise these notes in ten bullet points, one sentence each.")


def numbers(seed: int):
    """An endless, reproducible series of integers (a 64-bit linear congruential generator)."""
    state = seed
    while True:
        state = (state * 6364136223846793005 + 1442695040888963407) % 2 ** 64
        yield state >> 33


def note(index: int, draw) -> str:
    pick = lambda options: options[next(draw) % len(options)]  # noqa: E731
    day, month = 1 + next(draw) % 28, pick(MONTHS)
    spent = 500 + next(draw) % 48000
    return (f"Note {index}, {day} {month}. {pick(PEOPLE)} from {pick(TEAMS)} reported that project "
            f"{pick(PROJECTS)} {pick(STATUSES)}. Spent so far: {spent} euros out of {spent + 1000 + next(draw) % 20000}. "
            f"{pick(PEOPLE)} will {pick(ACTIONS)} before {1 + next(draw) % 28} {pick(MONTHS)}. "
            f"The meeting took place at {pick(PLACES)}.")


def secret_code(target: int) -> str:
    draw = numbers(target)
    return f"{CODE_WORDS[next(draw) % len(CODE_WORDS)]}-{CODE_WORDS[next(draw) % len(CODE_WORDS)]}-{10 + next(draw) % 90}"


def corpus(characters: int, target: int) -> str:
    """Invented meeting notes, at least `characters` long, with one fact in the middle."""
    draw, notes, size = numbers(SEED), [], 0
    while size < characters:
        notes.append(note(len(notes) + 1, draw))
        size += len(notes[-1]) + 1
    notes.insert(len(notes) // 2, FACT.format(code=secret_code(target)))
    return "\n".join(notes)


# ---------------------------------------------------------------------------------------------------
# The measure.

def question(prompt: str, tokens: int) -> Request:
    return Request(prompt=prompt, max_tokens=tokens, temperature=TEMPERATURE, thinking=THINKING)


def measure(candidate: Candidate, target: int, characters_per_token: float) -> dict:
    text = corpus(int(target * characters_per_token), target)
    # A unique first line: the engine cannot reuse what it read for the previous size.
    prompt = f"Reference {uuid.uuid4()}.\nHere are meeting notes.\n\n{text}\n\n{QUESTION}"
    result = timing.ask(candidate, question(prompt, ANSWER_TOKENS))
    result.update(target=target, fact_found=secret_code(target) in result["answer"].lower(),
                  text_sha256=hashlib.sha256(text.encode()).hexdigest()[:12])
    del result["answer"]  # a speed result holds numbers only
    return result


def calibrate(candidate: Candidate) -> float:
    """Characters per token of this text for this model, from a short question. Also warms the model up."""
    sample = corpus(6000, 0)
    tokens = timing.ask(candidate, question(sample + "\n\nAnswer with the single word: ready.", 8))["prompt_tokens"]
    return len(sample) / tokens if tokens else 3.6


def arguments(parser) -> None:
    parser.add_argument("--steps", help="context sizes to try, in tokens, comma-separated (default 2000,8000,30000,60000)")
    parser.add_argument("--pause", type=int, help="seconds of rest between two sizes, to let the computer cool down")


def settings_from(options) -> dict:
    given = {}
    if options.steps:
        given["steps"] = [int(step) for step in options.steps.split(",") if step.strip()]
    if options.pause is not None:
        given["pause"] = options.pause
    return given


def run(candidate: Candidate, settings: dict, words: dict, say) -> dict:
    steps, results, problem = sorted(settings["steps"]), [], None
    try:
        say(words["calibrating"])
        ratio = calibrate(candidate)
        for index, target in enumerate(steps):
            if index and settings["pause"]:
                time.sleep(settings["pause"])
            say(words["running"].format(target=thousands(target)))
            result = measure(candidate, target, ratio)
            if result["prompt_tokens"] and result["prompt_tokens"] < CUT_BELOW * target:
                problem = words["cut_short"].format(target=thousands(target), tokens=thousands(result["prompt_tokens"]))
                break
            results.append(result)
    except Refused as error:
        key = "too_big" if error.status in (400, 413) or "context" in error.body.lower() else "failed"
        problem = words[key].format(target=steps[len(results)] if len(results) < len(steps) else "?", error=str(error)[:160])
    except (OSError, ValueError) as error:
        problem = words["failed"].format(target=steps[len(results)] if len(results) < len(steps) else "?", error=str(error)[:160])
    return {"settings": {"steps": steps, "temperature": TEMPERATURE, "thinking": THINKING, "answer_tokens": ANSWER_TOKENS},
            "results": results, "complete": len(results) == len(steps), "problem": problem}


# ---------------------------------------------------------------------------------------------------
# The result, in words.

def reading(result: dict) -> int | None:
    """Tokens read per second. A result made before version 0.5.0 does not hold it: it is then taken from the wait,
    which is written to a tenth of a second."""
    if result.get("read_tokens_per_s"):
        return result["read_tokens_per_s"]
    tokens, wait = result.get("prompt_tokens"), result.get("first_word_s")
    return round(tokens / wait) if tokens and wait else None


def lines(document: dict, words: dict) -> list[str]:
    out = []
    for result in document["results"]:
        speed = words["speed"].format(value=decimal(result["tokens_per_s"], words)) if result["tokens_per_s"] else words["no_speed"]
        read = reading(result)
        out.append(words["speed_line"].format(
            tokens=thousands(result["prompt_tokens"] or result["target"]),
            wait=duration(result["first_word_s"] or result["total_s"], words), speed=speed,
            reading=words["reading"].format(value=thousands(read)) if read else "",
            fact=words["found"] if result["fact_found"] else words["missed"]))
    return out


def table(document: dict, reference: dict | None, words: dict) -> list[str]:
    """Markdown table for the report; with the reference run next to it, size by size, when there is one."""
    theirs = {result["target"]: result for result in (reference or {}).get("results", [])}
    cells = lambda result: [""] * 4 if not result else [  # noqa: E731
        duration(result["first_word_s"] or result["total_s"], words),
        thousands(reading(result)) if reading(result) else "-",
        decimal(result["tokens_per_s"], words) if result["tokens_per_s"] else "-",
        words["found"] if result["fact_found"] else words["missed"]]
    columns = [words["col_tokens"], words["col_wait"], words["col_reading"], words["col_speed"], words["col_fact"]]
    if theirs:
        columns += [words["col_ref"].format(name=column) for column in columns[1:]]
    out = ["| " + " | ".join(columns) + " |", "|" + "---:|" * len(columns)]
    for result in document["results"]:
        row = [thousands(result["prompt_tokens"] or result["target"])] + cells(result)
        out.append("| " + " | ".join(row + (cells(theirs.get(result["target"])) if theirs else [])) + " |")
    return out
