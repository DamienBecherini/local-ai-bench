"""A fake local server for the tests: no model and no graphics card needed."""
import contextlib
import hashlib
import io
import json
import math
import platform
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from localbench import awake, cli
from localbench.sandboxes.inside import Server  # a local server that does not ask the system for its own name


def likely_words(content: str, variant: str = "") -> list[tuple[str, float]]:
    """Twenty words and the logarithm of their probability, drawn from the question: the same question gives the
    same words. A `variant` is another file of the same model: the same words, with other probabilities."""
    weights = [1 + byte for byte in hashlib.sha256(content.encode()).digest()[:20]]
    if variant:
        weights = [weight + byte % 128 for weight, byte in zip(weights, hashlib.sha256((variant + content).encode()).digest())]
    total = sum(weights) / 0.9  # a tenth of the probability goes to words that are not listed
    return sorted(((f"w{index}", math.log(weight / total)) for index, weight in enumerate(weights)), key=lambda pair: -pair[1])


class FakeServer(BaseHTTPRequestHandler):
    """Speaks just enough of the OpenAI chat API. For the speed trial it finds the code in the text, as a
    good model would, and refuses a prompt longer than `limit` characters. For a question listed in
    `answers`, it gives that answer. For a question that asks for probabilities (logprobs), it gives the words
    of `next_words`, or invented ones (likely_words)."""
    limit = 10 ** 9
    finds_the_fact = True
    reads_images = True
    answers: dict = {}
    seen: list = []          # (body, key) of each question received
    listed: list = []        # the key of each request for the list of models
    model = "fake-model"
    redirects_to = None      # an address: every request is redirected there
    thinks = ""              # what the model thinks before it answers, marked apart as a real server does
    counts_at_most = None    # a number of tokens: a longer text is shortened without a word, as some servers do
    error_in_answer = None   # a message: sent as an error in the middle of the answer
    gives_probabilities = True  # False: answers a question that asks for probabilities without them
    next_words = None        # a function: the question -> [(word, logarithm of its probability)], the likeliest first
    variant = ""             # another value: another file of the same model, see likely_words

    def log_message(self, *_):
        pass

    def redirect(self):
        self.send_response(302)
        self.send_header("Location", self.redirects_to + self.path)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        type(self).listed.append(self.headers.get("Authorization"))
        if self.redirects_to:
            return self.redirect()
        self.reply(200, {"data": [{"id": self.model}]})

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
        if body.get("logprobs"):
            return self.reply(200, self.with_probabilities(content, body))
        if content in self.answers:
            words = self.answers[content].split(" ")
        else:
            code = content.split("Lisbon office is ")[1].split(".")[0] if "Lisbon office is " in content else "?"
            words = [code if self.finds_the_fact else "no idea"] + ["word"] * 39
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if self.error_in_answer:
            self.wfile.write(f"data: {json.dumps({'error': {'code': 500, 'message': self.error_in_answer}})}\n\n".encode())
            return
        if self.thinks:
            self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'reasoning_content': self.thinks}}]})}\n\n".encode())
        for word in words[:body["max_tokens"]]:
            event = {"choices": [{"delta": {"content": word + " "}}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        usage = {"prompt_tokens": min(len(content) // 4, self.counts_at_most or 10 ** 9),
                 "completion_tokens": min(len(words), body["max_tokens"])}
        self.wfile.write(f"data: {json.dumps({'choices': [], 'usage': usage})}\n\ndata: [DONE]\n\n".encode())


    def with_probabilities(self, content, body):
        """A whole answer of one token, with the likeliest tokens at its place, as the OpenAI chat API gives them."""
        if not self.gives_probabilities:
            return {"choices": [{"message": {"role": "assistant", "content": "word"}, "logprobs": None}]}
        words = (type(self).next_words or (lambda text: likely_words(text, self.variant)))(content)
        entry = lambda pair: {"token": pair[0], "logprob": pair[1], "bytes": list(pair[0].encode())}  # noqa: E731
        first = {**entry(words[0]), "top_logprobs": [entry(pair) for pair in words[:body.get("top_logprobs", 0)]]}
        return {"choices": [{"message": {"role": "assistant", "content": words[0][0]}, "logprobs": {"content": [first]}}],
                "usage": {"prompt_tokens": len(content) // 4, "completion_tokens": 1}}


class ServerTest(unittest.TestCase):
    """A test case with the fake server running, and bench() to call the command line."""

    @classmethod
    def setUpClass(cls):
        cls.server = Server(("127.0.0.1", 0), FakeServer)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeServer.limit, FakeServer.finds_the_fact, FakeServer.reads_images = 10 ** 9, True, True
        FakeServer.answers, FakeServer.seen, FakeServer.listed, FakeServer.model = {}, [], [], "fake-model"
        FakeServer.redirects_to = FakeServer.counts_at_most = FakeServer.error_in_answer = None
        FakeServer.thinks, FakeServer.variant = "", ""
        FakeServer.gives_probabilities, FakeServer.next_words = True, None
        # No test asks the real system to stay awake, but those of tests/test_awake.py that say so.
        quiet = unittest.mock.patch.dict(awake.WAYS, {platform.system(): lambda: lambda: None})
        quiet.start()
        self.addCleanup(quiet.stop)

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
