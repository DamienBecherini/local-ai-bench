"""Runs INSIDE the sandbox: the only way out, and it leads to one place.

The sandbox has no network. This small HTTP server listens on its own 127.0.0.1; what it receives is
written to its standard output as frames, and the answers come back on its standard input. On the other
side of that pipe the bench (localbench/door.py) passes each request to the candidate, and to nothing
else. The key of the candidate is added out there: it never enters the sandbox.

This file is copied into the sandbox as it is: standard library only, and no import from the bench.

    python3 inside.py <port>
"""
import itertools
import json
import os
import queue
import struct
import sys
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HEADER = struct.Struct(">cII")  # kind, number of the request, size of what follows
REQUEST, HEAD, DATA, END = b"R", b"H", b"D", b"E"
LONGEST = 31 * 2 ** 20  # the bench takes no message longer than 32 MB (localbench/door.py): a question with its images is far below
answers: dict = {}
numbers = itertools.count(1)
writing = threading.Lock()


def send(kind: bytes, number: int, payload: bytes = b"") -> None:
    with writing:
        sys.stdout.buffer.write(HEADER.pack(kind, number, len(payload)) + payload)
        sys.stdout.buffer.flush()


def receive() -> None:
    """Hands each frame to the request that waits for it. When the pipe closes, the door is shut: stop."""
    stream = sys.stdin.buffer
    while True:
        header = stream.read(HEADER.size)
        if len(header) < HEADER.size:
            os._exit(0)
        kind, number, size = HEADER.unpack(header)
        payload = stream.read(size)
        if number in answers:
            answers[number].put((kind, payload))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def relay(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= LONGEST:  # read before it is refused, a question of any length would fill the memory
            return self.send_error(413)
        number = next(numbers)
        answers[number] = waiting = queue.Queue()
        body = self.rfile.read(size)
        asked = json.dumps({"method": self.command, "path": self.path, "type": self.headers.get("Content-Type") or ""}).encode()
        send(REQUEST, number, struct.pack(">I", len(asked)) + asked + body)
        try:
            while True:
                kind, payload = waiting.get()
                if kind == HEAD:
                    head = json.loads(payload)
                    self.send_response(head["status"])
                    self.send_header("Content-Type", head.get("type") or "application/json")
                    self.send_header("Connection", "close")  # no length: the answer ends when the connection closes
                    self.end_headers()
                elif kind == DATA:
                    self.wfile.write(payload)
                    self.wfile.flush()
                else:
                    break
        except OSError:
            pass  # the program that asked went away
        finally:
            del answers[number]

    do_GET = do_POST = relay


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """As HTTPServer does, without asking the system for the name of the address: nobody reads that name, and
        on some systems the answer takes half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


if __name__ == "__main__":
    threading.Thread(target=receive, daemon=True).start()
    server = Server(("127.0.0.1", int(sys.argv[1])), Handler)
    send(HEAD, 0, b"ready")  # the bench waits for this before it lets anything start
    server.serve_forever()
