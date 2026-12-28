"""A fake local server for the tests: no model and no graphics card needed."""
import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from localbench import cli


class FakeServer(BaseHTTPRequestHandler):
    """Speaks just enough of the OpenAI chat API. For the speed trial it finds the code in the text, as a
    good model would, and refuses a prompt longer than `limit` characters. For a question listed in
    `answers`, it gives that answer."""
    limit = 10 ** 9
    finds_the_fact = True
    reads_images = True
    answers: dict = {}
    seen: list = []

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.reply(200, {"data": [{"id": "fake-model"}]})

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        content = body["messages"][0]["content"]
        type(self).seen.append((body, self.headers.get("Authorization")))
        if isinstance(content, list):
            if not self.reads_images:
                return self.reply(500, {"error": {"message": "image input is not supported"}})
            content = next(part["text"] for part in content if part["type"] == "text")
        if len(content) > self.limit:
            return self.reply(400, {"error": {"message": "the request exceeds the available context size"}})
        if content in self.answers:
            words = self.answers[content].split(" ")
        else:
            code = content.split("Lisbon office is ")[1].split(".")[0] if "Lisbon office is " in content else "?"
            words = [code if self.finds_the_fact else "no idea"] + ["word"] * 39
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for word in words[:body["max_tokens"]]:
            event = {"choices": [{"delta": {"content": word + " "}}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        usage = {"prompt_tokens": len(content) // 4, "completion_tokens": min(len(words), body["max_tokens"])}
        self.wfile.write(f"data: {json.dumps({'choices': [], 'usage': usage})}\n\ndata: [DONE]\n\n".encode())


class ServerTest(unittest.TestCase):
    """A test case with the fake server running, and bench() to call the command line."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeServer.limit, FakeServer.finds_the_fact, FakeServer.reads_images = 10 ** 9, True, True
        FakeServer.answers, FakeServer.seen = {}, []

    def bench(self, trial, *arguments, folder=None):
        """Runs `python bench.py <trial>` against the fake server. Returns (exit code, output, errors, result folder)."""
        if folder is None:
            temporary = tempfile.TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
            folder = temporary.name
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([trial, "--url", self.url, "--output", str(folder), "--lang", "en", *arguments])
        return code, out.getvalue(), err.getvalue(), Path(folder)
