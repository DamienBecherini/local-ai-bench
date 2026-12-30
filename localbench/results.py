"""The result file: the same envelope for every trial, so that results can be gathered and compared.

    bench       name and version of this tool, trial, date
    machine     the computer (localbench/machine.py)
    candidate   the model that took the trial, and how it was reached
    judge       who graded what a program cannot check; null when everything was checked by program
    sandbox, agent   for a trial where the model acts: where it was allowed to work, and through which tool
    settings    what the trial sent (sizes, temperature, thinking...)
    results     one entry per measure, proper to the trial
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import NAME, VERSION

MODEL_FILES = (".gguf", ".ggml", ".bin", ".safetensors")


def public_model(name: str) -> str:
    """The model name as it is written in a result. Some servers name a model by the path of its file,
    and a path holds the name of somebody's folder: only the file name is kept. A name such as
    "publisher/model" is not a path and stays whole."""
    is_path = "\\" in name or name.startswith(("/", "~", ".")) or re.match(r"[A-Za-z]:[\\/]", name) \
        or name.lower().endswith(MODEL_FILES)
    return re.split(r"[\\/]", name.rstrip("\\/"))[-1] if is_path else name


def document(trial: str, machine: dict, candidate: dict, note: str, outcome: dict) -> dict:
    now = datetime.now()
    candidate = {**candidate, "model": public_model(str(candidate.get("model") or ""))}
    return {"bench": {"name": NAME, "version": VERSION, "trial": trial, "date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M}"},
            "machine": machine, "candidate": candidate, "judge": None, "note": note,
            **{kind: outcome[kind] for kind in ("sandbox", "agent") if kind in outcome},
            "settings": outcome["settings"], "complete": outcome["complete"], "results": outcome["results"]}


def cards(machine: dict, words: dict) -> str:
    size = lambda card: words["gb"].format(value=card["vram_gb"]) if card.get("vram_gb") else ""  # noqa: E731
    return " + ".join(f"{card['name']} {size(card)}".strip() for card in machine["gpu"])


def system(machine: dict) -> str:
    return " ".join(part for part in (machine.get("system"), machine.get("system_version")) if part)


def power_limit(card: dict, words: dict) -> str:
    """"card limited to 50 W (65 W at most)", or nothing when it is not known."""
    limit, most = card.get("power_limit_w"), card.get("power_max_w")
    if not limit:
        return ""
    return words["power_limit"].format(value=limit) + (words["power_most"].format(value=most) if most else "")


def state_at_start(machine: dict, words: dict) -> list[str]:
    """What changes from one run to the next on the same computer."""
    parts = []
    used = [card["vram_used_mb"] for card in machine["gpu"] if card.get("vram_used_mb") is not None]
    if used:
        parts.append(words["vram_used"].format(value=sum(used)))
    if machine.get("ram_available_gb") is not None:
        parts.append(words["ram_free"].format(value=str(machine["ram_available_gb"]).replace(".", words["decimal"])))
    if machine.get("power"):
        parts.append(words["power_" + machine["power"]])
    return parts


def header(doc: dict, words: dict) -> list[str]:
    """The first lines of what the person shares: tool, computer, model."""
    machine, candidate = doc["machine"], doc["candidate"]
    ram = words["gb"].format(value=machine["ram_gb"]) if machine.get("ram_gb") else words["unknown"]
    lines = [words["header"].format(name=doc["bench"]["name"], version=doc["bench"]["version"],
                                    trial=doc["bench"]["trial"], date=doc["bench"]["date"]),
             words["hardware"].format(gpu=cards(machine, words) or words["unknown"], ram=ram,
                                      cpu=machine.get("cpu") or words["unknown"])]
    details = [system(machine)] + [words["driver"].format(value=card["driver"]) for card in machine["gpu"] if card.get("driver")]
    details += [power_limit(card, words) for card in machine["gpu"]]
    details = [part for part in details + state_at_start(machine, words) if part]
    if details:
        lines.append(words["system"].format(details=" | ".join(details)))
    model = words["model"].format(model=candidate["model"])
    if candidate.get("engine"):
        model += " | " + words["engine"].format(engine=candidate["engine"])
    if candidate.get("place") == "remote":
        model += " | " + words["remote"]
    lines.append(model)
    if doc.get("note"):
        lines.append(words["note"].format(note=doc["note"]))
    return lines


def save(doc: dict, lines: list[str], folder: Path) -> Path:
    """Writes <trial>-<date>.json and .txt; returns the path of the text file."""
    folder.mkdir(parents=True, exist_ok=True)
    name = folder / f"{doc['bench']['trial']}-{datetime.now():%Y%m%d-%H%M}"
    name.with_suffix(".txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    name.with_suffix(".json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return name.with_suffix(".txt")


def read(path: Path) -> dict | None:
    """A result file of this tool, or None when the file is something else."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("bench"), dict) and "trial" in doc["bench"] else None


def whole(doc: dict) -> bool:
    """Has the parts every result holds: a file written by hand or by something else may not."""
    return (isinstance(doc.get("machine"), dict) and isinstance(doc["machine"].get("gpu"), list)
            and isinstance(doc.get("candidate"), dict) and isinstance(doc["candidate"].get("model"), str)
            and isinstance(doc.get("settings"), dict) and isinstance(doc.get("results"), list)
            and isinstance(doc["bench"].get("date"), str))


def latest(folder: Path, keep=lambda doc: True) -> dict[str, dict]:
    """The most recent result of each trial found in a folder, among those `keep` accepts."""
    found: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")):
        doc = read(path)
        if doc and keep(doc):
            key = (doc["bench"]["date"], doc["bench"].get("time", ""))
            previous = found.get(doc["bench"]["trial"])
            if not previous or key >= (previous["bench"]["date"], previous["bench"].get("time", "")):
                found[doc["bench"]["trial"]] = doc
    return found
