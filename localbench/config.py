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


def load(path: str | None, trial_defaults: dict[str, dict], given: dict) -> dict:
    """`path`: the file named by --config, or None to read bench.toml of the current folder when it exists.
    `trial_defaults`: {"speed": {...}}. `given`: what the command line said, in the same shape."""
    settings = merge(copy.deepcopy(DEFAULTS), copy.deepcopy(trial_defaults))
    file = Path(path) if path else Path(DEFAULT_FILE)
    if path or file.is_file():
        with file.open("rb") as stream:
            settings = merge(settings, tomllib.load(stream))
    return merge(settings, given)
