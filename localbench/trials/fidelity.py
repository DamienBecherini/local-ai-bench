"""Fidelity trial: how far is a compressed file from a more faithful file of the same model?

In beta, off by default (BETA below): the one local engine it was tried on does not give the same probabilities
twice for the same file. Only for a server that gives the probabilities of the words it could write (logprobs). Short
invented texts are cut at several places; the model is asked to continue, and the bench keeps what it finds
likely as the first word, with the probabilities. Alone, a run only records that. With --reference <an earlier
result>, it is compared with it, position by position: same first word or not, and how far the probabilities are.

It measures a damage, not a quality: a file can be far from its reference and still answer well. The texts
are data: data/fidelity/<set>/texts.json.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from .. import results as result_files
from ..ports import Candidate, Refused, Request, SettingsError
from ..words import said
from .speed import numbers  # the reproducible series of integers: the same draws on every Python

BETA = True  # runs only with --beta, or beta = true in the settings: the method is not settled
DEFAULTS = {"data": "mix-1", "reference": ""}
DATA = Path(__file__).resolve().parents[2] / "data" / "fidelity"
TEMPERATURE = 0
THINKING = "off"  # the first word of the answer is then a word of the text, not of a reflection
TOP = 20  # the likeliest first words kept at each position: the most the OpenAI chat API gives
ENOUGH = 2  # fewer words than that is not a distribution: the server did not give its probabilities
FLOOR = 1e-6  # the least probability counted for "everything else": the values of a server are rounded
DRAWS = 1000
SEED = 20261230
PIECE = re.compile(r"\w+|[^\w\s]")  # a word, or one sign: a text is cut just before one of them


# ---------------------------------------------------------------------------------------------------
# The texts, and where they are cut.

def cut(text: str, percent: int) -> str:
    """The beginning of a text, up to the piece found at `percent` of its pieces; no space left at the end,
    because servers do not all keep it."""
    starts = [found.start() for found in PIECE.finditer(text)]
    return text[:starts[len(starts) * percent // 100]].rstrip()


def load(name: str) -> dict:
    """The set of texts, with every question built: everybody sends the same ones."""
    folder = DATA / str(name)
    if Path(str(name)).name != name or not (folder / "texts.json").is_file():  # a name, not a path
        raise SettingsError(f"no set of texts named '{name}' in data/fidelity/")
    data = json.loads((folder / "texts.json").read_text(encoding="utf-8"))
    data["cases"] = [{"id": text["id"], "category": text["category"], "cut": percent,
                      "prompt": data["instruction"] + "\n\n" + cut(text["text"], percent)}
                     for text in data["texts"] for percent in data["cuts"]]
    data["prompts"] = hashlib.sha256("\x00".join(case["prompt"] for case in data["cases"]).encode()).hexdigest()[:12]
    return data


# ---------------------------------------------------------------------------------------------------
# The measure.

def distribution(words: list[tuple[str, float]]) -> dict[str, float]:
    """The likeliest first words with the logarithm of their probability, the likeliest first. Two pieces that
    read the same are one word here (their probabilities are added): what is compared is what can be read."""
    chances: dict[str, float] = {}
    for word, logprob in words:
        if isinstance(logprob, (int, float)) and math.isfinite(logprob):
            chances[word] = chances.get(word, 0.0) + math.exp(min(logprob, 0.0))
    kept = sorted(((word, chance) for word, chance in chances.items() if chance > 0), key=lambda pair: (-pair[1], pair[0]))
    return {word: round(math.log(chance), 5) for word, chance in kept}


def compare(mine: dict[str, float], theirs: dict[str, float]) -> dict:
    """One position, against the reference (`theirs`).

    same     the likeliest first word is the same
    kl       Kullback-Leibler divergence from the reference, in nats, counted on the words both lists hold plus
             one box for everything else. Grouping words can only hide a difference: it is a lower bound of the
             real divergence.
    covered  the share of the probability of the reference that those common words carry: what the divergence
             really looked at. Near zero, the two lists have nothing in common and the divergence says nothing.
    """
    reference = {word: math.exp(value) for word, value in theirs.items()}
    candidate = {word: math.exp(value) for word, value in mine.items()}
    common = [word for word in reference if word in candidate]
    covered = sum(reference[word] for word in common)
    rest_theirs, rest_mine = max(1 - covered, FLOOR), max(1 - sum(candidate[word] for word in common), FLOOR)
    divergence = sum(reference[word] * math.log(reference[word] / candidate[word]) for word in common) \
        + rest_theirs * math.log(rest_theirs / rest_mine)
    return {"same": next(iter(mine)) == next(iter(theirs)), "kl": round(max(divergence, 0.0), 5), "covered": round(min(covered, 1.0), 4)}


def reference(path: str, data: dict) -> tuple[dict, str]:
    """An earlier result of this trial, to compare with: {(text, cut): words}, and what it was (model, engine,
    date). Its path is not kept: a path holds the name of somebody's folder."""
    doc = result_files.read(Path(path))
    if not doc or doc["bench"]["trial"] != "fidelity" or not result_files.whole(doc):
        raise SettingsError(f"'{Path(path).name}' is not a result of the fidelity trial (give the .json file of an earlier run)")
    if doc["settings"].get("prompts") != data["prompts"]:
        raise SettingsError(f"'{Path(path).name}' was made with other texts than the set {data['id']} of this version: the two runs cannot be compared")
    candidate = doc["candidate"]
    what = ", ".join(part for part in (candidate["model"], candidate.get("engine"), f"{doc['bench']['date']} {doc['bench'].get('time', '')}".strip()) if part)
    tops = {}
    for result in doc["results"]:  # read again as a list of words: a file can have been changed by hand
        if isinstance(result, dict) and isinstance(result.get("top"), dict):
            tops[(result.get("id"), result.get("cut"))] = distribution(list(result["top"].items()))
    return tops, what


def arguments(parser) -> None:
    parser.add_argument("--reference", help="the .json result of an earlier run of this trial, made with a more faithful file "
                                            "of the same model: this run is compared with it")


def settings_from(options) -> dict:
    return {"reference": options.reference} if options.reference else {}


class NoProbabilities(Exception):
    """The server answered the first question without the probabilities of its words."""


def measure(candidate: Candidate, case: dict, theirs: dict | None, first: bool) -> dict:
    question = Request(prompt=case["prompt"], max_tokens=1, temperature=TEMPERATURE, thinking=THINKING)
    top = distribution(candidate.next_word(question, TOP))
    if first and len(top) < ENOUGH:
        raise NoProbabilities
    result = {"id": case["id"], "category": case["category"], "cut": case["cut"], "top": top}
    known = (theirs or {}).get((case["id"], case["cut"])) or {}
    if len(top) >= ENOUGH and len(known) >= ENOUGH:
        result.update(compare(top, known))
    return result


def run(candidate: Candidate, settings: dict, words: dict, say) -> dict:
    data = load(settings["data"])
    theirs, what = reference(settings["reference"], data) if settings["reference"] else (None, "")  # read before anything is asked
    results, problem = [], None
    try:
        for text in data["texts"]:
            mine: list[dict] = []
            for case in (case for case in data["cases"] if case["id"] == text["id"]):
                mine.append(measure(candidate, case, theirs, first=not results and not mine))
            results += mine
            compared = [result for result in mine if "kl" in result]
            if compared:
                say(words["fidelity_progress"].format(name=text["id"], same=sum(result["same"] for result in compared), compared=len(compared),
                                                      kl=number(sum(result["kl"] for result in compared) / len(compared), 4, words)))
            else:
                say(words["fidelity_progress_alone"].format(name=text["id"], measured=sum(len(result["top"]) >= ENOUGH for result in mine),
                                                            positions=len(mine)))
    except NoProbabilities:
        problem = words["fidelity_no_probabilities"]
    except Refused as error:
        problem = words["fidelity_refused"].format(error=str(error)[:160])
    except (OSError, ValueError) as error:
        problem = words["fidelity_failed"].format(error=str(error)[:160])
    described = {"data": data["id"], "prompts": data["prompts"], "texts": len(data["texts"]), "positions": len(data["cases"]),
                 "top": TOP, "temperature": TEMPERATURE, "thinking": THINKING}
    if what:
        described["reference"] = what
    return {"settings": described, "results": results, "complete": len(results) == len(data["cases"]), "problem": problem}


# ---------------------------------------------------------------------------------------------------
# The result, in words.

def number(value: float, digits: int, words: dict) -> str:
    return f"{value:.{digits}f}".replace(".", words["decimal"])


def interval(by_text: list[list[float]]) -> tuple[float, float]:
    """Between which values the mean stays when the texts are drawn again, 95 times out of 100. Whole texts are
    drawn, not positions: the five positions of one text are not five independent measures."""
    draw, means = numbers(SEED), []
    for _ in range(DRAWS):
        values = [value for _ in by_text for value in by_text[next(draw) % len(by_text)]]
        means.append(sum(values) / len(values))
    means.sort()
    return means[DRAWS * 25 // 1000], means[DRAWS * 975 // 1000 - 1]


def summary(document: dict) -> dict:
    """What was measured, and when a reference was given: the totals, the margin, and the detail per family."""
    results = document["results"]
    compared = [result for result in results if "kl" in result]
    total = {"positions": len(results), "measured": sum(len(result["top"]) >= ENOUGH for result in results),
             "texts": len({result["id"] for result in results}), "compared": len(compared), "families": {}}
    for result in results:
        family = total["families"].setdefault(result["category"], {"positions": 0, "compared": 0, "same": 0, "kl": 0.0})
        family["positions"] += 1
        if "kl" in result:
            family["compared"], family["same"], family["kl"] = family["compared"] + 1, family["same"] + result["same"], family["kl"] + result["kl"]
    for family in total["families"].values():
        family["kl"] = family["kl"] / family["compared"] if family["compared"] else None
    if compared:
        by_text: dict[str, list[float]] = {}
        for result in compared:
            by_text.setdefault(result["id"], []).append(result["kl"])
        low, high = interval(list(by_text.values()))
        total.update(same=sum(result["same"] for result in compared), kl=sum(result["kl"] for result in compared) / len(compared),
                     low=low, high=high, covered=sum(result["covered"] for result in compared) / len(compared))
    return total


def lines(document: dict, words: dict) -> list[str]:
    total, settings = summary(document), document["settings"]
    out = [words["fidelity_measured"].format(measured=total["measured"], positions=total["positions"], texts=total["texts"],
                                             data=settings["data"], top=settings["top"])]
    if not total["compared"]:
        return out + [words["fidelity_alone"]]
    out += [words["fidelity_reference"].format(reference=settings.get("reference", "?")),
            words["fidelity_same"].format(same=total["same"], compared=total["compared"],
                                          percent=number(100 * total["same"] / total["compared"], 1, words)),
            words["fidelity_kl"].format(mean=number(total["kl"], 4, words), low=number(total["low"], 4, words),
                                        high=number(total["high"], 4, words), draws=DRAWS,
                                        covered=number(100 * total["covered"], 1, words))]
    out += [words["fidelity_family"].format(name=said(name, words), same=family["same"], compared=family["compared"],
                                            kl=number(family["kl"], 4, words))
            for name, family in total["families"].items() if family["compared"]]
    if total["compared"] < total["positions"]:
        out.append(words["fidelity_not_compared"].format(count=total["positions"] - total["compared"]))
    return out


def table(document: dict, reference: dict | None, words: dict) -> list[str]:
    """Markdown: one line per family of texts. The comparison is the one made during the run, with the file the
    person gave: the repository holds no reference run for this trial, and `reference` is not read."""
    total = summary(document)
    if not total["compared"]:
        out = [f"| {words['col_family']} | {words['col_positions']} |", "|---|---:|"]
        out += [f"| {said(name, words)} | {family['positions']} |" for name, family in total["families"].items()]
        return out + [f"| **{words['total']}** | **{total['positions']}** |"]
    shown = lambda kl: "" if kl is None else number(kl, 4, words)  # noqa: E731
    row = lambda *cells: "| " + " | ".join(str(cell) for cell in cells) + " |"  # noqa: E731
    out = [f"| {words['col_family']} | {words['col_compared']} | {words['col_same']} | {words['col_divergence']} |", "|---|---:|---:|---:|"]
    out += [row(said(name, words), family["compared"], family["same"], shown(family["kl"])) for name, family in total["families"].items()]
    return out + [row(f"**{words['total']}**", f"**{total['compared']}**", f"**{total['same']}**", f"**{shown(total['kl'])}**")]
