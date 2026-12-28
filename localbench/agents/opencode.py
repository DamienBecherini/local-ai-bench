"""Agent tool adapter: OpenCode (https://opencode.ai), called once per task with `opencode run`.

OpenCode gets its settings from an environment variable, so nothing is written next to the files of the
task. It is told that the model lives at the door of the sandbox; it holds no key (the bench adds the
key outside), and it is not told how the model should think (the bench adds that outside too, from the
[candidate.thinking] table, as for the other trials).

Inside the sandbox every tool is allowed: the sandbox is what protects, not the permissions of the tool.

Settings, from the [agent] table:

    command       how OpenCode is called inside the sandbox
    prepare       a command run once in each new sandbox before OpenCode (the image may keep what
                  OpenCode needs at its first start somewhere to copy from); empty: nothing
    temperature   of the model, for the agent
    context       the context window OpenCode is told the model has, in tokens
    output        the longest answer OpenCode asks for, in tokens
    images        true: OpenCode may show images to the model (a model that cannot read them fails those tasks)
"""
from __future__ import annotations

import json

from ..ports import Outcome, Workspace
from ..words import printable

DEFAULTS = {"command": ["opencode"], "prepare": [], "temperature": 0.4, "context": 65536, "output": 8192, "images": True}
PROVIDER = "bench"
ENVIRONMENT = {"OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1", "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
               "OPENCODE_DISABLE_MODELS_FETCH": "1"}
PERMISSION = {"edit": "allow", "bash": "allow", "external_directory": "deny", "webfetch": "deny", "websearch": "deny"}
SHOWN_OF_A_PROBLEM = 300
MOST_TOKENS = 10 ** 9  # more than any step of a task: a bigger number in an event is not a count
MOST_REPLY = 200_000  # characters of the last message handed to a check


def count(table, name: str) -> int:
    """A number of tokens of an event, or 0 when what stands there is not one: the model can make the tool print anything."""
    value = table.get(name) if isinstance(table, dict) else None
    return value if type(value) is int and 0 <= value < MOST_TOKENS else 0


def read(printed: str) -> Outcome:
    """What `opencode run --format json` printed, one event per line; a line that is not an event is skipped.
    The counts are what the agent tool says of itself: an indication, not a measure taken by the bench."""
    outcome, events = Outcome(), []
    for line in printed.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict) and isinstance(event.get("part"), dict):
            events.append(event)
    for event in events:
        part = event["part"]
        if event.get("type") == "text":
            outcome.reply = str(part.get("text") or "")[:MOST_REPLY]  # the last one stays
        elif event.get("type") == "tool_use":
            outcome.tools += 1
        elif event.get("type") == "step_finish":
            tokens = part.get("tokens")
            outcome.turns += 1
            outcome.tokens_written += count(tokens, "output") + count(tokens, "reasoning")
            outcome.tokens_read += count(tokens, "input") + count(tokens.get("cache") if isinstance(tokens, dict) else None, "read")
    return outcome


class OpenCode:
    def __init__(self, settings: dict):
        self.settings = {**DEFAULTS, **settings}
        self.command = [str(word) for word in self.settings["command"]]
        self.version = ""

    def describe(self) -> dict:
        return {"adapter": "opencode", "version": self.version or "unknown",
                **{name: self.settings[name] for name in ("temperature", "context", "output", "images")}}

    def config(self, model_url: str, model: str) -> dict:
        kinds = ["text"] + (["image"] if self.settings["images"] else [])
        described = {"name": model, "attachment": bool(self.settings["images"]), "reasoning": True, "tool_call": True, "temperature": True,
                     "modalities": {"input": kinds, "output": ["text"]},
                     "limit": {"context": self.settings["context"], "output": self.settings["output"]}}
        return {"$schema": "https://opencode.ai/config.json",
                "provider": {PROVIDER: {"npm": "@ai-sdk/openai-compatible", "name": "local-ai-bench",
                                        "options": {"baseURL": model_url.rstrip("/") + "/v1", "apiKey": "none"},  # the real key stays outside
                                        "models": {model: described}}},
                "enabled_providers": [PROVIDER], "model": f"{PROVIDER}/{model}", "small_model": f"{PROVIDER}/{model}",
                "default_agent": "build", "agent": {"build": {"temperature": self.settings["temperature"]}},
                "share": "disabled", "autoupdate": False, "permission": PERMISSION}

    def work(self, box: Workspace, prompt: str, model_url: str, model: str, seconds: int) -> Outcome:
        if self.settings["prepare"]:
            box.run([str(word) for word in self.settings["prepare"]], 120)
        if not self.version:
            code, printed = box.run(self.command + ["--version"], 60)
            if code != 0:
                return Outcome(problem=f"OpenCode does not start in the sandbox: {printable(printed, SHOWN_OF_A_PROBLEM)}", trace=printed)
            self.version = printable((printed.strip().splitlines() or [""])[-1], 40)
        environment = {**ENVIRONMENT, "OPENCODE_CONFIG_CONTENT": json.dumps(self.config(model_url, model))}
        code, printed = box.run(self.command + ["run", "--format", "json", "--title", "bench", prompt], seconds, environment)
        outcome = read(printed)
        outcome.finished, outcome.trace = code is not None, printed
        if not outcome.turns:  # the model was never heard: nothing to say about it
            outcome.problem = f"OpenCode got no answer from the model: {printable(printed[-4 * SHOWN_OF_A_PROBLEM:], 4 * SHOWN_OF_A_PROBLEM)[-SHOWN_OF_A_PROBLEM:]}"
        return outcome


def create(settings: dict) -> OpenCode:
    return OpenCode(settings)
