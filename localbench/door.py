"""The door of a sandbox, seen from the bench: the one way out, and where it leads.

A sandbox has no network. A small server runs inside it (localbench/sandboxes/inside.py) and writes what
it is asked to a pipe; this module reads that pipe and hands each request to `answer`, a function of the
bench. For the office trial, `answer` is the candidate: the agent tool in the sandbox can talk to the
model, and to nothing else. Whatever the sandbox adapter, the pipe is the standard input and output of a
command, so nothing has to be shared between the computer and the sandbox: no port, no file.
"""
from __future__ import annotations

import json
import struct
import threading
from typing import Callable, Iterator

HEADER = struct.Struct(">cII")  # kind, number of the request, size of what follows: the same as in inside.py
REQUEST, HEAD, DATA, END = b"R", b"H", b"D", b"E"

# answer(method, path, content type, body) -> (status, content type, pieces of the body)
Answer = Callable[[str, str, str, bytes], tuple[int, str, Iterator[bytes]]]


class Door:
    def __init__(self, process, answer: Answer):
        """`process`: the command that runs inside.py in the sandbox, with its two pipes open."""
        self.process, self.answer, self.writing = process, answer, threading.Lock()
        self.asked: list[tuple[str, str]] = []  # (method, path) of everything that went through: the trial can show it
        ready = self.read()
        if not ready or ready[:2] != (HEAD, 0):
            raise OSError("the door of the sandbox did not open")
        threading.Thread(target=self.listen, daemon=True).start()

    def exactly(self, size: int) -> bytes | None:
        """That many bytes of the pipe, or None when it closed: a pipe gives a long message in several pieces."""
        data = b""
        while len(data) < size:
            try:
                piece = self.process.stdout.read(size - len(data))
            except (OSError, ValueError):  # closed on this side
                return None
            if not piece:
                return None
            data += piece
        return data

    def read(self) -> tuple[bytes, int, bytes] | None:
        header = self.exactly(HEADER.size)
        if header is None:
            return None
        kind, number, size = HEADER.unpack(header)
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

    def serve(self, number: int, payload: bytes) -> None:
        size = struct.unpack(">I", payload[:4])[0]
        asked, body = json.loads(payload[4:4 + size]), payload[4 + size:]
        self.asked.append((asked["method"], asked["path"]))
        try:
            status, kind, pieces = self.answer(asked["method"], asked["path"], asked["type"], body)
            self.send(HEAD, number, json.dumps({"status": status, "type": kind}).encode())
            for piece in pieces:
                self.send(DATA, number, piece)
        except Exception as error:  # the sandbox gets an error to read, the bench goes on
            self.send(HEAD, number, json.dumps({"status": 502, "type": "application/json"}).encode())
            self.send(DATA, number, json.dumps({"error": {"message": f"the bench could not reach the model: {error!r}"[:300]}}).encode())
        self.send(END, number)

    def close(self) -> None:
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        self.process.kill()
        self.process.wait()
