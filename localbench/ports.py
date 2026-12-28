"""The ports: what the bench needs from the outside world, said without naming any product.

A trial (localbench/trials/) only knows these classes. An adapter (localbench/candidates/, later
localbench/judges/) translates one of them to a real tool: a server that speaks the OpenAI chat API, a
command, another API. The adapter is chosen by its name in the configuration, so adding one is adding a
file: no trial changes, and no "if this model, then..." anywhere.

Each adapter module exposes one function: create(settings: dict) -> the object described here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, Protocol


class Refused(Exception):
    """The other side answered with an error: its status and the start of its message."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status, self.body = status, body


class SettingsError(Exception):
    """A setting or a data file the bench cannot use as it is: said to the person, nothing is measured."""


@dataclass(frozen=True)
class Image:
    data: bytes
    media_type: str  # "image/png", "image/jpeg"


@dataclass(frozen=True)
class Request:
    """One question to the candidate. `thinking` is a level name ("off", "low"...): how a given server is
    told to think is written in the configuration of the candidate, not here."""
    prompt: str
    max_tokens: int
    temperature: float
    thinking: str | None = None
    images: tuple[Image, ...] = ()


@dataclass(frozen=True)
class Chunk:
    """One piece of a streamed answer. The trial takes the times, not the adapter: every engine is
    measured the same way."""
    text: str = ""
    thinking: bool = False  # a piece of reflection was received (its text is not kept)
    usage: dict = field(default_factory=dict)  # prompt_tokens, completion_tokens, when the server tells


class Candidate(Protocol):
    """The model that takes the bench."""

    def model_name(self) -> str:
        """The model that will answer. May ask the server; raises OSError or Refused when it cannot."""

    def describe(self) -> dict:
        """What goes into the result file about this candidate: adapter, model, place. Never a key."""

    def cautions(self) -> list[str]:
        """What the person should know before the trial starts, as names of messages (localbench/lang/):
        a key about to travel unencrypted, for instance. Empty most of the time."""

    def forward(self, method: str, path: str, content_type: str, body: bytes) -> tuple[int, str, Iterator[bytes]]:
        """For an agent tool that works in a sandbox: passes its request to the model as it is, and returns
        the status, the content type and the pieces of the answer. The key is added here, outside the
        sandbox. An error of the model is an answer like another: it is returned, not raised."""

    def stream(self, request: Request) -> Iterator[Chunk]:
        """Sends the question and yields the answer piece by piece. Raises Refused or OSError."""


class Workspace(Protocol):
    """One sandbox, opened for one task: a work folder that an agent tool may change, and nothing else."""

    def put(self, files: dict[str, bytes]) -> None:
        """Copies files into the work folder: {"folder/name.txt": content}."""

    def files(self) -> dict[str, bytes]:
        """What the work folder holds now. Read into memory: what comes out of a sandbox is never run."""

    def run(self, command: list[str], seconds: int, environment: dict | None = None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Exit code (None when stopped at the time limit), and what it printed."""

    def door(self, answer) -> str:
        """Opens the one way out and returns its address as seen from inside. Each request that comes
        through is handed to answer(method, path, content type, body) -> (status, content type, pieces)."""

    def asked(self) -> list[tuple[str, str]]:
        """(method, path) of every request that went through the door."""

    def close(self) -> None:
        """Stops everything that runs inside and throws the sandbox away."""


class Sandbox(Protocol):
    """Where an agent tool is allowed to work. The agent is a program driven by a model: it runs
    commands. The sandbox decides what those commands can reach."""

    def describe(self) -> dict:
        """What goes into the result: the adapter and what it guarantees (files, network, rights, limits).
        Two sandboxes do not protect the same way, so a result says which one was used."""

    def open(self) -> Workspace:
        """A new, empty sandbox. Raises SettingsError when it cannot be made (tool missing, image missing)."""


class Judge(Protocol):
    """A model that grades what a program cannot check. Optional, and used by no trial yet: speed and
    vision are checked by program only. Two grades given by different judges cannot be compared, so
    describe() is written into every result a judge has graded."""

    def describe(self) -> dict:
        """Adapter, model really used, version of the grading instructions."""

    def grade(self, instructions: str, question: str, expected: str, answer: str) -> dict:
        """One grade for one answer: {"scores": {criterion: number}, "errors": [text]}."""
