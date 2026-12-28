"""Tests of ramp.py against a fake local server: no model and no graphics card needed.

    python -m unittest discover -s tests
"""
import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ramp  # noqa: E402


class FakeServer(BaseHTTPRequestHandler):
    """Speaks just enough of the OpenAI chat API. It finds the code in the text, as a good model would,
    and refuses a prompt longer than `limit` characters."""
    limit = 10 ** 9
    finds_the_fact = True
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
        prompt = body["messages"][0]["content"]
        type(self).seen.append((body, self.headers.get("Authorization")))
        if len(prompt) > self.limit:
            return self.reply(400, {"error": {"message": "the request exceeds the available context size"}})
        code = prompt.split("Lisbon office is ")[1].split(".")[0] if "Lisbon office is " in prompt else "?"
        words = [code if self.finds_the_fact else "no idea"] + ["word"] * 39
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for word in words[:body["max_tokens"]]:
            event = {"choices": [{"delta": {"content": word + " "}}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        usage = {"prompt_tokens": len(prompt) // 4, "completion_tokens": min(len(words), body["max_tokens"])}
        self.wfile.write(f"data: {json.dumps({'choices': [], 'usage': usage})}\n\ndata: [DONE]\n\n".encode())


class RampTest(unittest.TestCase):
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
        FakeServer.limit, FakeServer.finds_the_fact, FakeServer.seen = 10 ** 9, True, []

    def run_ramp(self, *arguments):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ramp.main(["--url", self.url, "--output", folder.name, "--lang", "en", *arguments])
        return code, out.getvalue(), err.getvalue(), Path(folder.name)

    def test_the_text_is_the_same_for_everybody(self):
        text = ramp.corpus(20000, 8000)
        self.assertEqual(text, ramp.corpus(20000, 8000))
        self.assertGreaterEqual(len(text), 20000)
        # A longer text starts with the same notes: only the place of the hidden fact moves.
        notes = [line for line in ramp.corpus(40000, 8000).splitlines() if line.startswith("Note ")]
        self.assertEqual(notes[:20], [line for line in text.splitlines() if line.startswith("Note ")][:20])

    def test_one_fact_in_the_middle(self):
        lines = ramp.corpus(20000, 8000).splitlines()
        facts = [index for index, line in enumerate(lines) if "archive room" in line]
        self.assertEqual(len(facts), 1)
        self.assertAlmostEqual(facts[0] / len(lines), 0.5, delta=0.05)
        self.assertIn(ramp.secret_code(8000), lines[facts[0]])
        self.assertNotEqual(ramp.secret_code(8000), ramp.secret_code(30000))

    def test_a_full_run(self):
        code, out, err, folder = self.run_ramp("--steps", "8000,2000", "--note", "test bench")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Model: fake-model", out)
        self.assertIn("Note: test bench", out)
        self.assertEqual(out.count("hidden fact found"), 2)
        saved = json.loads(next(folder.glob("ramp-*.json")).read_text(encoding="utf-8"))
        self.assertEqual([result["target"] for result in saved["results"]], [2000, 8000])  # smallest first
        for result in saved["results"]:
            self.assertNotIn("answer", result)
            self.assertAlmostEqual(result["prompt_tokens"] / result["target"], 1, delta=0.1)  # calibration works
            self.assertEqual(result["completion_tokens"], 40)
        self.assertEqual(next(folder.glob("ramp-*.txt")).read_text(encoding="utf-8").strip(),
                         out.split("Lines to share:")[1].split("Saved:")[0].strip())

    def test_each_question_starts_differently(self):
        self.run_ramp("--steps", "2000,2001")
        starts = [body["messages"][0]["content"][:60] for body, _ in FakeServer.seen[1:]]
        self.assertEqual(len(set(starts)), 2)
        self.assertTrue(all(body["stream"] for body, _ in FakeServer.seen))

    def test_a_fact_the_model_misses(self):
        FakeServer.finds_the_fact = False
        code, out, _, _ = self.run_ramp("--steps", "2000")
        self.assertEqual(code, 0)
        self.assertIn("hidden fact NOT found", out)

    def test_a_context_too_large_stops_the_run(self):
        FakeServer.limit = 60000
        code, out, err, folder = self.run_ramp("--steps", "2000,8000,30000,60000")
        self.assertEqual(code, 1)
        self.assertIn("30000 tokens: refused by the server", err)
        self.assertEqual(out.count("hidden fact found"), 2)  # what was measured is kept
        self.assertEqual(len(json.loads(next(folder.glob("ramp-*.json")).read_text(encoding="utf-8"))["results"]), 2)

    def test_no_server(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ramp.main(["--url", "http://127.0.0.1:9", "--lang", "en"])
        self.assertEqual(code, 2)
        self.assertIn("Is the model started?", err.getvalue())

    def test_the_key_comes_from_the_environment_only(self):
        with unittest.mock.patch.dict("os.environ", {ramp.KEY_VARIABLE: "secret-for-the-test\r\n"}):
            self.run_ramp("--steps", "2000")
        self.assertTrue(all(key == "Bearer secret-for-the-test" for _, key in FakeServer.seen))

    def test_the_report_in_french(self):
        context = {"date": "2026-12-28", "gpu": [("Some Card", 8)], "ram_gb": 32, "cpu": "Some CPU", "model": "m", "note": ""}
        result = {"prompt_tokens": 201301, "target": 200000, "first_word_s": 106.4, "total_s": 111.0,
                  "tokens_per_s": 62.7, "fact_found": True}
        lines = ramp.report([result], context, ramp.MESSAGES["fr"])
        self.assertEqual(lines[1], "Carte : Some Card 8 Go | RAM : 32 Go | Processeur : Some CPU")
        self.assertEqual(lines[-1], "201 301 jetons : premier mot après 1 min 46 s, puis 62,7 jetons/s, fait caché trouvé")
        english = ramp.report([dict(result, first_word_s=3.04)], dict(context, gpu=[]), ramp.MESSAGES["en"])
        self.assertEqual(english[1], "GPU: unknown | RAM: 32 GB | CPU: Some CPU")
        self.assertIn("first word after 3.0 s, then 62.7 tokens/s", english[-1])

    def test_messages_exist_in_every_language(self):
        keys = set(ramp.MESSAGES["en"])
        for code, words in ramp.MESSAGES.items():
            self.assertEqual(set(words), keys, code)

    def test_a_short_answer_gives_no_speed(self):
        result = ramp.ask(self.url, "fake-model", "hello", 5)
        self.assertIsNone(result["tokens_per_s"])
        self.assertEqual(result["completion_tokens"], 5)


if __name__ == "__main__":
    unittest.main()
