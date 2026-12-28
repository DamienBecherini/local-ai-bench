"""Vision trial: does the model read documents right?

Invented documents with known values (amounts, dates, names, times). The model gets one image and one
question; a program then looks for each expected value in its answer (localbench/checks.py). No judge.

The documents and the questions are data: data/vision/<set>/cases.json and its images.
"""
from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path

from .. import checks, timing
from ..ports import Candidate, Image, Refused, Request, SettingsError
from ..words import decimal

DEFAULTS = {"data": "fr-1", "thinking": ["off", "low"], "runs": 1, "only": []}
DATA = Path(__file__).resolve().parents[2] / "data" / "vision"
TEMPERATURE = 0
ANSWER_TOKENS = 3000
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def load(name: str) -> dict:
    """The set of documents, with each image read and checked against its fingerprint: everybody shows
    the model the same pixels."""
    folder = DATA / str(name)
    if Path(str(name)).name != name or not (folder / "cases.json").is_file():  # a name, not a path: the sets live in data/vision/
        raise SettingsError(f"no set of documents named '{name}' in data/vision/")
    data = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    for case in data["cases"]:
        path = folder / case["image"]
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != case["sha256"]:
            raise SettingsError(f"{path.name} is not the published image (different fingerprint)")
        case["picture"] = Image(content, MEDIA_TYPES[path.suffix.lower()])
    return data


def arguments(parser) -> None:
    parser.add_argument("--thinking", help="thinking levels to try, comma-separated (default off,low)")
    parser.add_argument("--runs", type=int, help="how many times each document is shown (default 1)")
    parser.add_argument("--only", help="documents to show, by name, comma-separated (default: all)")


def settings_from(options) -> dict:
    given = {}
    if options.thinking:
        given["thinking"] = [level.strip() for level in options.thinking.split(",") if level.strip()]
    if options.runs is not None:
        given["runs"] = options.runs
    if options.only:
        given["only"] = [name.strip() for name in options.only.split(",") if name.strip()]
    return given


def show(candidate: Candidate, case: dict, thinking: str) -> dict:
    answer = timing.ask(candidate, Request(prompt=case["question"], max_tokens=ANSWER_TOKENS, temperature=TEMPERATURE,
                                           thinking=thinking, images=(case["picture"],)))
    absent = checks.missing(answer["answer"], case["expected"])
    return {"id": case["id"], "level": case["level"], "thinking": thinking, "expected": len(case["expected"]),
            "found": len(case["expected"]) - len(absent), "missing": [item["shown"] for item in absent],
            "seconds": answer["total_s"], "completion_tokens": answer["completion_tokens"], "answer": answer["answer"]}


def run(candidate: Candidate, settings: dict, words: dict, say) -> dict:
    data = load(settings["data"])
    unknown = [name for name in settings["only"] if name not in [case["id"] for case in data["cases"]]]
    if unknown:
        raise SettingsError(f"no document named {', '.join(map(str, unknown))} in the set {data['id']}")
    if not isinstance(settings["runs"], int) or settings["runs"] < 1:
        raise SettingsError("the number of runs is 1 or more")
    cases = [case for case in data["cases"] if not settings["only"] or case["id"] in settings["only"]]
    planned, results, problem = len(cases) * len(settings["thinking"]) * settings["runs"], [], None
    try:
        for thinking in settings["thinking"]:
            for turn in range(1, settings["runs"] + 1):
                for case in cases:
                    result = show(candidate, case, thinking)
                    result["run"] = turn
                    results.append(result)
                    say(words["vision_progress"].format(name=case["id"], thinking=level_name(thinking, words),
                                                        found=result["found"], expected=result["expected"],
                                                        seconds=decimal(result["seconds"], words)))
    except Refused as error:
        problem = words["no_images" if not results else "vision_failed"].format(error=str(error)[:160])
    except (OSError, ValueError) as error:
        problem = words["vision_failed"].format(error=str(error)[:160])
    return {"settings": {"data": data["id"], "thinking": settings["thinking"], "runs": settings["runs"],
                         "temperature": TEMPERATURE, "answer_tokens": ANSWER_TOKENS, "documents": [case["id"] for case in cases]},
            "results": results, "complete": len(results) == planned, "problem": problem}


# ---------------------------------------------------------------------------------------------------
# The result, in words.

def level_name(thinking: str, words: dict) -> str:
    return words.get("thinking_" + thinking) or words["thinking_other"].format(level=thinking)


def summary(document: dict) -> dict:
    """Per thinking level: values found, documents fully right, median time, and what was missed."""
    out = {}
    for thinking in dict.fromkeys(result["thinking"] for result in document["results"]):
        mine = [result for result in document["results"] if result["thinking"] == thinking]
        missed: dict[str, dict[str, int]] = {}  # document -> value -> how many times it was missed
        for result in mine:
            for value in result["missing"]:
                counts = missed.setdefault(result["id"], {})
                counts[value] = counts.get(value, 0) + 1
        out[thinking] = {"found": sum(result["found"] for result in mine), "expected": sum(result["expected"] for result in mine),
                         "right": sum(result["found"] == result["expected"] for result in mine), "shown": len(mine),
                         "runs": max(result.get("run", 1) for result in mine),
                         "median_s": round(statistics.median(result["seconds"] for result in mine), 1), "missed": missed}
    return out


def lines(document: dict, words: dict) -> list[str]:
    out = []
    for thinking, total in summary(document).items():
        out.append(words["vision_line"].format(thinking=level_name(thinking, words), found=total["found"],
                                               expected=total["expected"], right=total["right"], shown=total["shown"],
                                               seconds=decimal(total["median_s"], words)))
        for name, counts in total["missed"].items():  # with several runs: how many times out of how many
            values = [value if total["runs"] == 1 else f"{value} ({count}/{total['runs']})" for value, count in counts.items()]
            out.append(words["vision_missed"].format(name=name, values=", ".join(values)))
    return out


def table(document: dict, reference: dict | None, words: dict) -> list[str]:
    """Markdown: one line per document, one column per thinking level, the reference run next to it."""
    def scores(source: dict | None) -> dict:
        totals: dict = {}
        for result in (source or {}).get("results", []):
            found, expected = totals.get((result["id"], result["thinking"]), (0, 0))
            totals[(result["id"], result["thinking"])] = (found + result["found"], expected + result["expected"])
        return totals

    mine, theirs = scores(document), scores(reference)
    theirs = {key: value for key, value in theirs.items() if key in mine}  # compare what both have shown
    levels = list(dict.fromkeys(thinking for _, thinking in mine))
    shared = [thinking for thinking in levels if any(level == thinking for _, level in theirs)]
    columns = [words["col_document"]] + [level_name(thinking, words) for thinking in levels] \
        + [words["col_ref"].format(name=level_name(thinking, words)) for thinking in shared]
    out = ["| " + " | ".join(columns) + " |", "|---|" + "---:|" * (len(columns) - 1)]
    cell = lambda totals, key: "{} / {}".format(*totals[key]) if key in totals else ""  # noqa: E731
    for name in dict.fromkeys(result["id"] for result in document["results"]):
        out.append("| " + " | ".join([name] + [cell(mine, (name, thinking)) for thinking in levels]
                                     + [cell(theirs, (name, thinking)) for thinking in shared]) + " |")
    total = lambda totals, thinking: "**{} / {}**".format(  # noqa: E731
        sum(found for (_, level), (found, _) in totals.items() if level == thinking),
        sum(expected for (_, level), (_, expected) in totals.items() if level == thinking))
    out.append("| " + " | ".join([f"**{words['total']}**"] + [total(mine, thinking) for thinking in levels]
                                 + [total(theirs, thinking) for thinking in shared]) + " |")
    return out
