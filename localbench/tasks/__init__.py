"""Task sets of the office trial.

A set is data plus checks:

    data/office/<set>/tasks.json     the requests and the start files (text files inside, other files next to it)
    localbench/tasks/<set>.py        what a right result looks like: CHECKS = {task id: function}

The start files are the same bytes for everybody: text files are written with the newline the set names,
the other files are checked against their fingerprint.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..ports import SettingsError

DATA = Path(__file__).resolve().parents[2] / "data" / "office"


@dataclass(frozen=True)
class Task:
    id: str
    level: str
    prompt: str  # what is typed to the agent tool
    files: dict  # the start files: {"folder/name.txt": bytes}
    check: Callable  # check(Work) -> [(criterion, passed, detail)]
    needs: tuple = ()  # what the sandbox must hold for this task besides python3 and node: "browser" (see tools.OFFERS)


def load(name: str) -> tuple[dict, list[Task]]:
    """The set and its tasks. `name` is the name of a folder of data/office/, not a path."""
    folder = DATA / str(name)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(name)) or not (folder / "tasks.json").is_file():
        raise SettingsError(f"no set of tasks named '{name}' in data/office/")
    data = json.loads((folder / "tasks.json").read_text(encoding="utf-8"))
    checks = importlib.import_module(f"{__name__}.{name.replace('-', '_')}").CHECKS
    tasks = []
    for task in data.pop("tasks"):
        files = {path: text.replace("\n", data["newline"]).encode("utf-8") for path, text in task["files"].items()}
        for path, kept in task.get("binary", {}).items():
            files[path] = (folder / kept["file"]).read_bytes()
            if hashlib.sha256(files[path]).hexdigest() != kept["sha256"]:
                raise SettingsError(f"{kept['file']} is not the published file (different fingerprint)")
        tasks.append(Task(task["id"], task["level"], task["prompt"], files, checks[task["id"]], tuple(task.get("needs", ()))))
    return data, tasks
