"""The door of a sandbox, seen from the bench: the one way out, and where it leads.

A sandbox has no network. A small server runs inside it (localbench/sandboxes/inside.py) and writes what
it is asked to a pipe; this module reads that pipe and hands each request to `answer`, a function of the
bench. For the office trial, `answer` is the candidate: the agent tool in the sandbox can talk to the
model, and to nothing else. Whatever the sandbox adapter, the pipe is the standard input and output of a
command, so nothing has to be shared between the computer and the sandbox: no port, no file.

What comes through that pipe is written by programs the model controls: it is read as hostile. A message
is bounded in size, a message that makes no sense is dropped, and no more than a few requests are served
at once.
"""
from __future__ import annotations

import json
import struct
import threading
from typing import Callable, Iterator

HEADER = struct.Struct(">cII")  # kind, number of the request, size of what follows: the same as in inside.py
REQUEST, HEAD, DATA, END = b"R", b"H", b"D", b"E"
MOST_BYTES = 32 * 2 ** 20  # the longest message taken from the sandbox: a question with its images is far below
MOST_AT_ONCE = 8  # requests served at the same time; an agent tool asks one question at a time, sometimes two
OPENING_SECONDS = 60  # the server inside says it is ready at once, or something is wrong

# answer(method, path, content type, body) -> (status, content type, pieces of the body)
Answer = Callable[[str, str, str, bytes], tuple[int, str, Iterator[bytes]]]


class Door:
    def __init__(self, process, answer: Answer):
        """`process`: the command that runs inside.py in the sandbox, with its two pipes open."""
        self.process, self.answer, self.writing = process, answer, threading.Lock()
        self.asked: list[tuple[str, str]] = []  # (method, path) of everything that went through: the trial can show it
        self.closed, self.free = threading.Event(), threading.BoundedSemaphore(MOST_AT_ONCE)
        late = threading.Timer(OPENING_SECONDS, process.kill)  # a pipe has no time limit of its own
        late.start()
        try:
            ready = self.read()
        finally:
            late.cancel()
        if not ready or ready[:2] != (HEAD, 0):
            self.close()
            raise OSError("the door of the sandbox did not open")
        threading.Thread(target=self.listen, daemon=True).start()

    def exactly(self, size: int) -> bytes | None:
        """That many bytes of the pipe, or None when it closed: a pipe gives a long message in several pieces."""
        data = bytearray()
        while len(data) < size:
            try:
                piece = self.process.stdout.read(size - len(data))
            except (OSError, ValueError):  # closed on this side
                return None
            if not piece:
                return None
            data += piece
        return bytes(data)

    def read(self) -> tuple[bytes, int, bytes] | None:
        """The next message, or None when the pipe closed or when the message is longer than any honest one:
        the door then stops listening, and the sandbox is left with no way out."""
        header = self.exactly(HEADER.size)
        if header is None:
            return None
        kind, number, size = HEADER.unpack(header)
        if size > MOST_BYTES:
            return None
        payload = self.exactly(size)
        return None if payload is None else (kind, number, payload)

    def send(self, kind: bytes, number: int, payload: bytes = b"") -> None:
        with self.writing:
            try:
                self.process.stdin.write(HEADER.pack(kind, number, len(payload)) + payload)
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass  # the sandbox is closed: nobody is waiting for this

    def listen(self) -> None:
        while frame := self.read():
            kind, number, payload = frame
            if kind == REQUEST:
                threading.Thread(target=self.serve, args=(number, payload), daemon=True).start()

    def refuse(self, number: int, status: int, message: str) -> None:
        self.send(HEAD, number, json.dumps({"status": status, "type": "application/json"}).encode())
        self.send(DATA, number, json.dumps({"error": {"message": message[:300]}}).encode())

    def serve(self, number: int, payload: bytes) -> None:
        if not self.free.acquire(blocking=False):
            self.refuse(number, 429, "too many requests at once through the door of the sandbox")
            return self.send(END, number)
        pieces = None
        try:
            size = struct.unpack(">I", payload[:4])[0]
            asked, body = json.loads(payload[4:4 + size]), payload[4 + size:]
            method, path, kind = str(asked["method"]), str(asked["path"]), str(asked["type"])
            self.asked.append((method, path))
            status, kind, pieces = self.answer(method, path, kind, body)
            self.send(HEAD, number, json.dumps({"status": status, "type": kind}).encode())
            for piece in pieces:
                if self.closed.is_set():  # the task is over: the model must not go on working for it
                    break
                self.send(DATA, number, piece)
        except Exception as error:  # the sandbox gets an error to read, the bench goes on
            self.refuse(number, 502, f"the bench could not pass this request to the model: {error!r}")
        finally:
            if hasattr(pieces, "close"):
                pieces.close()  # hangs up on the model
            self.free.release()
        self.send(END, number)

    def close(self) -> None:
        """Stops the command first: on Windows, closing a pipe waits for the reading that is going on in the
        other thread, and a program of the sandbox can freeze the server that feeds it."""
        self.closed.set()
        try:
            self.process.kill()
        except OSError:
            pass
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass
        self.process.wait()
