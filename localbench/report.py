"""The report to publish: one Markdown page from the result files of a folder.

It gathers the most recent result of each trial and says what is needed to compare it with somebody
else's: system, graphics card and its memory, RAM, processor, model, engine, settings, and what was
already running at the start. The reference runs of the repository (results/reference/) are shown next
to the numbers when they exist.
"""
from __future__ import annotations

import importlib
from datetime import datetime
from pathlib import Path

from . import NAME, VERSION, results, trials

REFERENCE = Path(__file__).resolve().parent.parent / "results" / "reference"
ISSUES = "https://github.com/DamienBecherini/local-ai-bench/issues/new"


def readable(doc: dict) -> bool:
    """A result of a trial this version knows, with all its parts: the report reads nothing else."""
    return doc["bench"]["trial"] in trials.names() and results.whole(doc)


def identity(doc: dict) -> tuple:
    machine = doc["machine"]
    return (tuple(card["name"] for card in machine["gpu"]), machine.get("ram_gb"), machine.get("cpu"), doc["candidate"]["model"])


def rows(pairs: list[tuple[str, str]]) -> list[str]:
    """A two-column table. The values come from a result file: a "|" or a line break in one must not break the table."""
    cell = lambda value: str(value).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    return ["| | |", "|---|---|"] + [f"| {name} | {cell(value)} |" for name, value in pairs]


def card_row(card: dict, words: dict) -> str:
    parts = [card["name"]]
    if card.get("vram_gb"):
        parts.append(words["gb"].format(value=card["vram_gb"]))
    if card.get("driver"):
        parts.append(words["driver"].format(value=card["driver"]))
    return ", ".join(parts) + f" ({card['source']})"


LONGEST_LIST = 6  # a longer list of a setting is given by its size: the names are in the table below it


def setting(value) -> str:
    if not isinstance(value, list):
        return str(value)
    return " ".join(str(item) for item in value) if len(value) <= LONGEST_LIST else str(len(value))


def build(docs: dict[str, dict], references: dict[str, dict], words: dict) -> list[str]:
    """`docs`: the result of each trial, by trial name; `references`: the reference runs, same shape."""
    first = max(docs.values(), key=lambda doc: (doc["bench"]["date"], doc["bench"].get("time", "")))
    machine, candidate, unknown = first["machine"], first["candidate"], words["unknown"]
    ram = words["gb"].format(value=machine["ram_gb"]) if machine.get("ram_gb") else unknown
    cpu = machine.get("cpu") or unknown
    if machine.get("cpu_threads"):
        cpu += ", " + words["threads"].format(value=machine["cpu_threads"])
    out = ["# " + words["report_title"].format(name=NAME, gpu=results.cards(machine, words) or unknown, model=candidate["model"]), "",
           words["report_made"].format(date=f"{datetime.now():%Y-%m-%d}", name=NAME, version=VERSION), "",
           "## " + words["section_computer"], ""]
    out += rows([(words["row_system"], ", ".join(part for part in (results.system(machine), machine.get("architecture")) if part))]
                + [(words["row_gpu"], card_row(card, words)) for card in machine["gpu"] or [{"name": unknown, "source": "-"}]]
                + [(words["row_ram"], ram), (words["row_cpu"], cpu), (words["row_python"], machine.get("python") or unknown)])
    out += ["", "## " + words["section_model"], ""]
    out += rows([(words["row_model"], candidate["model"]),
                 (words["row_engine"], candidate.get("engine") or words["engine_missing"]),
                 (words["row_reached"], words["adapter"].format(name=candidate.get("adapter", "?")) + ", "
                  + words["place_" + candidate.get("place", "local")])])
    for trial, doc in docs.items():
        module = importlib.import_module(f"{__package__}.trials.{trial}")
        reference = references.get(trial)
        out += ["", "## " + words.get("trial_" + trial, trial), "",
                words["trial_run"].format(date=doc["bench"]["date"], time=doc["bench"].get("time", "?"), version=doc["bench"]["version"])]
        start = results.state_at_start(doc["machine"], words)
        if start:
            out.append(words["at_start"].format(details=", ".join(start)))
        out.append(words["settings"].format(details=", ".join(f"{name} {setting(value)}" for name, value in doc["settings"].items() if value != [])))
        if not doc.get("judge"):
            out.append(words["judge_none"])
        for kind in ("agent", "sandbox"):  # where the model was allowed to act, and through which tool
            if isinstance(doc.get(kind), dict):
                out.append(words["used_" + kind].format(details=", ".join(f"{name} {setting(value)}" for name, value in doc[kind].items()
                                                                          if not isinstance(value, dict))))
        if identity(doc) != identity(first):
            out.append(words["other_machine"].format(gpu=results.cards(doc["machine"], words) or unknown, model=doc["candidate"]["model"]))
        if not doc.get("complete", True):
            out.append(words["incomplete"])
        out += [""] + module.table(doc, reference, words) + [""] + ["    " + line for line in module.lines(doc, words)]
        if doc.get("note"):
            out += ["", words["note"].format(note=doc["note"])]
        if reference:
            out += ["", words["reference"].format(gpu=results.cards(reference["machine"], words) or unknown,
                                                  model=reference["candidate"]["model"], date=reference["bench"]["date"])]
            mine, theirs = doc["settings"].get("thinking"), reference["settings"].get("thinking")
            if mine != theirs:  # the same model at another level is another candidate
                out.append(words["reference_thinking"].format(mine=setting(mine), theirs=setting(theirs)))
    return out


def make(folder: Path, words: dict) -> tuple[Path | None, list[str]]:
    """Writes report-<date>.md in the folder of the results. Returns its path (None without results) and its lines."""
    docs = results.latest(folder, readable) if folder.is_dir() else {}
    if not docs:
        return None, []
    lines = build(docs, results.latest(REFERENCE, readable) if REFERENCE.is_dir() else {}, words)
    path = folder / f"report-{datetime.now():%Y%m%d-%H%M}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path, lines
