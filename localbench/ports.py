"""The ports: what the bench needs from the outside world, said without naming any product.

A trial (localbench/trials/) only knows these classes. An adapter (localbench/candidates/,
localbench/sandboxes/, localbench/agents/, later localbench/judges/) translates one of them to a real
tool: a server that speaks the OpenAI chat API, a container, a command, another API. The adapter is chosen by its name in the configuration, so adding one is adding a
file: no trial changes, and no "if this model, then..." anywhere.

Each adapter module exposes one function: create(settings: dict) -> the object described here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterator, Protocol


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

    def forward(self, method: str, path: str, content_type: str, body: bytes,
                thinking: str | None = None) -> tuple[int, str, Iterator[bytes]]:
        """For an agent tool that works in a sandbox: passes its request to the model, and returns the
        status, the content type and the pieces of the answer. The key is added here, outside the sandbox,
        and so is the way this server is told to think (`thinking`: a level name, as in Request). An error
        of the model is an answer like another: it is returned, not raised."""

    def thought(self) -> int:
        """How many characters of thinking the answers passed by forward() have carried so far: what the
        server marks as thinking, apart from the answer. A trial reads it before and after a task, because a
        level that was asked for is not a level that was obtained: a model may skip its thinking."""

    def stream(self, request: Request) -> Iterator[Chunk]:
        """Sends the question and yields the answer piece by piece. Raises Refused or OSError."""

    def next_word(self, request: Request, most: int) -> list[tuple[str, float]]:
        """What the model finds most likely as the first word of its answer (a token: a word or a piece of one):
        at most `most` of them, each with the natural logarithm of its probability, the likeliest first. An empty
        list when the server does not tell: what cannot be measured is not a zero. Raises Refused or OSError."""


class Workspace(Protocol):
    """One sandbox, opened for one task: a work folder that an agent tool may change, and nothing else."""

    def put(self, files: dict[str, bytes]) -> None:
        """Copies files into the work folder: {"folder/name.txt": content}."""

    def files(self) -> dict[str, bytes]:
        """What the work folder holds now. Read into memory: what comes out of a sandbox is never run."""

    def run(self, command: list[str], seconds: int, environment: dict | None = None,
            given_up: Callable[[], bool] | None = None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Exit code (None when stopped at the time limit, or before it because
        `given_up`, asked every second, said so), and what it printed."""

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

    def notices(self) -> list[tuple[str, dict]]:
        """What the person must read before a model works in it: what a program of this sandbox can see of the
        computer, as message names (localbench/lang) with their values. Empty when it sees nothing. Raises
        SettingsError when the person has something to do first."""

    def open(self) -> Workspace:
        """A new, empty sandbox. Raises SettingsError when it cannot be made (tool missing, image missing)."""


@dataclass
class Outcome:
    """What an agent tool did with one request."""
    reply: str = ""  # its last message to the person
    finished: bool = True  # False: stopped at the time limit
    turns: int = 0  # how many times it asked the model
    tokens_written: int = 0
    tokens_read: int = 0
    tools: int = 0  # how many times it used a tool (read a file, run a command...)
    problem: str = ""  # the tool itself did not work (not installed, could not reach the model): nothing was measured
    trace: str = ""  # what the tool printed while it worked, as it is: kept on the computer when asked, never in a result


class AgentTool(Protocol):
    """A program that turns a model into something that acts: it gives the model tools (read, write, run
    a command) and loops until the model says it is done. It always works inside a Workspace."""

    def describe(self) -> dict:
        """What goes into the result: adapter, version when known, settings that change what the model does."""

    def work(self, box: Workspace, prompt: str, model_url: str, model: str, seconds: int,
             given_up: Callable[[], bool] | None = None) -> Outcome:
        """Types `prompt` to the tool in the work folder of `box`, with the model reached at `model_url`
        (the door of the sandbox), and waits for the end or for the time limit. `given_up` goes to box.run()."""

    def patience(self, answer: bytes) -> float:
        """How many seconds the tool can stay without asking the model anything, after this answer of the model (as
        the server sent it): the time limit the tool puts on the commands the answer asks for, and a margin. Past
        it, the tool is frozen (localbench/silence.py). When in doubt, more: a breakdown is not a failure."""


class Judge(Protocol):
    """A model that grades what a program cannot check. Optional, and used by no trial yet: the trials
    are checked by program only. Two grades given by different judges cannot be compared, so
    describe() is written into every result a judge has graded."""

    def describe(self) -> dict:
        """Adapter, model really used, version of the grading instructions."""

    def grade(self, instructions: str, question: str, expected: str, answer: str) -> dict:
        """One grade for one answer: {"scores": {criterion: number}, "errors": [text]}."""
