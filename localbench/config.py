"""The settings: defaults, then the configuration file, then the command line. All of it is data.

The file is optional. Without one, the bench talks to a local server on http://127.0.0.1:8080.
See bench.example.toml for every setting.
"""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path

DEFAULT_FILE = "bench.toml"
DEFAULTS = {
    "language": "",  # empty: the language of the system
    "output": "my-results",
    "note": "",
    "gpu": "",  # empty: detected
    "awake": True,  # the computer and its screen are kept awake while a trial runs (localbench/awake.py)
    "beta": False,  # the trials still in beta (BETA = True in their file) refuse to run; True, or --beta: they run
    "candidate": {
        "adapter": "openai",
        "url": "http://127.0.0.1:8080",
        "model": "",  # empty: the first model the server lists
        "key_env": "BENCH_API_KEY",
        "engine": "",  # free text for the result: "llama.cpp b6123, context 65536"
        # How this server is told to think. A trial asks for a level by name; the fields of that level are
        # merged as they are into the request. An engine that does not know a field ignores it.
        "thinking": {"off": {"chat_template_kwargs": {"enable_thinking": False}},
                     "low": {"reasoning_effort": "low"},
                     "medium": {"reasoning_effort": "medium"},
                     "high": {"reasoning_effort": "high"}},
        "extra": {},
    },
    "judge": {"adapter": "none"},
    # For the trials where the model acts (office): where it is allowed to work, and through which tool.
    # The other settings of each are in the adapter file (localbench/sandboxes/, localbench/agents/).
    "sandbox": {"adapter": "docker"},
    "agent": {"adapter": "opencode"},
}
MERGE_DEPTH = 3  # [candidate.thinking] keeps the levels the file does not name; a level it names is replaced whole


def merge(base: dict, over: dict, depth: int = MERGE_DEPTH) -> dict:
    out = dict(base)
    for key, value in over.items():
        if depth > 1 and isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value, depth - 1)
        else:
            out[key] = value
    return out


def read(path: str | None) -> tuple[Path | None, dict]:
    """The settings file and what it holds. `path`: the file named by --config, or None to read bench.toml of
    the current folder when it exists. A file saved by Windows PowerShell starts with a mark (BOM): it is skipped."""
    file = Path(path) if path else Path(DEFAULT_FILE)
    if not path and not file.is_file():
        return None, {}
    return file, tomllib.loads(file.read_text(encoding="utf-8-sig"))


def load(path: str | None, trial_defaults: dict[str, dict], given: dict) -> dict:
    """`trial_defaults`: {"speed": {...}}. `given`: what the command line said, in the same shape."""
    settings = merge(copy.deepcopy(DEFAULTS), copy.deepcopy(trial_defaults))
    return merge(merge(settings, read(path)[1]), given)


# A settings file is not only numbers: these settings name a program this computer will run, or where what
# the bench sends goes (with the key, when a variable holds one). A file received from somebody else can set
# them: the bench shows them before it does anything.
SHOWN_WHEN_SET = (("candidate", "adapter"), ("candidate", "url"), ("candidate", "key_env"), ("sandbox", "adapter"),
                  ("sandbox", "command"), ("sandbox", "image"), ("agent", "adapter"), ("agent", "command"), ("agent", "prepare"))


def worth_showing(held: dict) -> list[tuple[str, object]]:
    """What a settings file sets among SHOWN_WHEN_SET, unless it is the default: [("sandbox.command", [...])]."""
    found = []
    for table, name in SHOWN_WHEN_SET:
        if isinstance(held.get(table), dict) and name in held[table] and held[table][name] != DEFAULTS.get(table, {}).get(name):
            found.append((f"{table}.{name}", held[table][name]))
    return found
