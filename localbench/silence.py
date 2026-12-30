"""Tells an agent tool that froze from a model that is slow.

The bench sees every question the agent tool asks the model (localbench/door.py). Between two questions the tool
runs what the model asked for, and it is the tool that stops a command that lasts too long. So when nothing is being
asked, and the longest wait the tool allows itself is over, the tool or the sandbox is stuck: the model can do nothing
about it, and waiting for the time limit of the task would only count a failure that is not its own.

A model that thinks for ten minutes is never taken for that: its answer is being waited for. Neither is a command that
waits for somebody at the keyboard: the tool stops it, and goes on. The agent tool says how long it can be silent
(AgentTool.patience): when in doubt it says more, because calling a failure of the model a breakdown would flatter it.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Iterator

MOST_KEPT = 4 * 2 ** 20  # bytes of one answer looked at: far more than a model writes at once


class Silence:
    def __init__(self, patience: Callable[[bytes], float], clock: Callable[[], float] = time.monotonic):
        """`patience(answer)`: how many seconds the agent tool may be silent after this answer of the model."""
        self.patience, self.clock, self.lock = patience, clock, threading.Lock()
        self.asking, self.until, self.frozen = 0, None, False

    def through(self, answer):
        """The same `answer` for the door of the sandbox, listened to on its way."""
        def listened(method, path, kind, body):
            with self.lock:
                self.asking += 1
            try:
                status, given, pieces = answer(method, path, kind, body)
            except BaseException:
                self.answered(b"")
                raise
            return status, given, self.heard(pieces)
        return listened

    def heard(self, pieces: Iterator[bytes]) -> Iterator[bytes]:
        kept = bytearray()

        def copied():
            for piece in pieces:
                kept.extend(piece[:MOST_KEPT - len(kept)])
                yield piece
        try:
            yield from copied()
        finally:
            if hasattr(pieces, "close"):
                pieces.close()  # hangs up on the model
            self.answered(bytes(kept))

    def answered(self, answer: bytes) -> None:
        until = self.clock() + self.patience(answer)
        with self.lock:
            self.asking -= 1
            self.until = max(self.until or until, until)  # a tool can ask two questions at once: the longest wait counts

    def too_long(self) -> bool:
        """True once the tool has been silent longer than it can be. Never before the first answer of the model: a tool
        that does not start is told apart by the trial."""
        with self.lock:
            if not self.asking and self.until is not None and self.clock() > self.until:
                self.frozen = True
            return self.frozen
