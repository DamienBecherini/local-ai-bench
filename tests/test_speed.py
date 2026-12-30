"""Tests of the speed trial against a fake local server.

    python -m unittest discover -s tests -t .
"""
import contextlib
import hashlib
import io
import json
import unittest
import unittest.mock
import uuid
from pathlib import Path

from localbench import cli, config, results, timing, words
from localbench.candidates import openai
from localbench.ports import Request
from localbench.trials import speed
from tests.fake import FakeServer, ServerTest

GOLDEN = json.loads((Path(__file__).parent / "golden" / "speed-0.1.0.json").read_text(encoding="utf-8"))


class SameMeasureAsVersion010(unittest.TestCase):
    """The reference run of 28 December 2026 was made with version 0.1.0 (context-ramp). These values were
    frozen from that version before the code moved: the text, the hidden codes and the request must not change."""

    def test_the_text_and_the_codes(self):
        for case in GOLDEN["corpus"]:
            text = speed.corpus(case["characters"], case["target"])
            self.assertEqual((len(text), hashlib.sha256(text.encode()).hexdigest()), (case["length"], case["sha256"]))
        self.assertEqual({str(target): speed.secret_code(int(target)) for target in GOLDEN["secret_codes"]}, GOLDEN["secret_codes"])
        self.assertEqual((speed.QUESTION, speed.ANSWER_TOKENS, speed.DEFAULTS["steps"]),
                         (GOLDEN["question"], GOLDEN["answer_tokens"], GOLDEN["default_steps"]))

    def test_the_request_is_the_same_byte_for_byte(self):
        candidate = openai.create({**config.DEFAULTS["candidate"], "url": "http://server", "model": "some-model"})
        sent = []

        @contextlib.contextmanager
        def record(path, body=None):
            sent.append((candidate.base + path, body))
            yield iter([b'data: {"choices":[{"delta":{"content":"x"}}]}\n', b"data: [DONE]\n"])

        fixed = uuid.UUID("00000000-0000-4000-8000-000000000000")
        with unittest.mock.patch.object(candidate, "open", record), unittest.mock.patch.object(speed.uuid, "uuid4", lambda: fixed):
            speed.measure(candidate, 2000, 3.6)
            speed.calibrate(candidate)
        for name, (url, body) in zip(("measure", "calibrate"), sent):
            prompt = body["messages"][0]["content"]
            body["messages"][0]["content"] = "<prompt>"
            self.assertEqual((url, json.dumps(body)), (GOLDEN[name]["url"], GOLDEN[name]["body_json"]), name)
            self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), GOLDEN[name]["prompt_sha256"], name)

    def test_the_reference_run_matches_the_text_of_today(self):
        reference = results.read(Path(__file__).parent.parent / "results" / "reference" / "speed.json")
        self.assertEqual(reference["bench"]["version"], "0.1.0")
        fingerprints = {case["target"]: case["sha256"][:12] for case in GOLDEN["corpus"]}
        self.assertEqual(reference["results"][0]["text_sha256"], fingerprints[2000])
        self.assertTrue(all(result["fact_found"] for result in reference["results"]))


class SpeedTest(ServerTest):
    def test_the_text_is_the_same_for_everybody(self):
        text = speed.corpus(20000, 8000)
        self.assertEqual(text, speed.corpus(20000, 8000))
        self.assertGreaterEqual(len(text), 20000)
        # A longer text starts with the same notes: only the place of the hidden fact moves.
        notes = [line for line in speed.corpus(40000, 8000).splitlines() if line.startswith("Note ")]
        self.assertEqual(notes[:20], [line for line in text.splitlines() if line.startswith("Note ")][:20])

    def test_one_fact_in_the_middle(self):
        lines = speed.corpus(20000, 8000).splitlines()
        facts = [index for index, line in enumerate(lines) if "archive room" in line]
        self.assertEqual(len(facts), 1)
        self.assertAlmostEqual(facts[0] / len(lines), 0.5, delta=0.05)
        self.assertIn(speed.secret_code(8000), lines[facts[0]])
        self.assertNotEqual(speed.secret_code(8000), speed.secret_code(30000))

    def test_a_full_run(self):
        code, out, err, folder = self.bench("speed", "--steps", "8000,2000", "--note", "test bench", "--engine", "fake engine 1.0")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Model: fake-model | Engine: fake engine 1.0", out)
        self.assertIn("Note: test bench", out)
        self.assertEqual(out.count("hidden fact found"), 2)
        saved = json.loads(next(folder.glob("speed-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(saved["bench"]["trial"], "speed")
        self.assertEqual(saved["candidate"], {"adapter": "openai", "model": "fake-model", "place": "local", "engine": "fake engine 1.0"})
        self.assertIsNone(saved["judge"])
        self.assertEqual([result["target"] for result in saved["results"]], [2000, 8000])  # smallest first
        for result in saved["results"]:
            self.assertNotIn("answer", result)
            self.assertAlmostEqual(result["prompt_tokens"] / result["target"], 1, delta=0.1)  # calibration works
            self.assertEqual(result["completion_tokens"], 40)
            self.assertGreater(result["read_tokens_per_s"], 0)
        self.assertEqual(next(folder.glob("speed-*.txt")).read_text(encoding="utf-8").strip(),
                         out.split("Lines to share:")[1].split("Saved:")[0].strip())

    def test_each_question_starts_differently(self):
        self.bench("speed", "--steps", "2000,2001")
        starts = [body["messages"][0]["content"][:60] for body, _ in FakeServer.seen[1:]]
        self.assertEqual(len(set(starts)), 2)
        self.assertTrue(all(body["stream"] for body, _ in FakeServer.seen))

    def test_a_fact_the_model_misses(self):
        FakeServer.finds_the_fact = False
        code, out, _, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 0)
        self.assertIn("hidden fact NOT found", out)

    def test_a_context_too_large_stops_the_run(self):
        FakeServer.limit = 60000
        code, out, err, folder = self.bench("speed", "--steps", "2000,8000,30000,60000")
        self.assertEqual(code, 1)
        self.assertIn("30000 tokens: refused by the server", err)
        self.assertEqual(out.count("hidden fact found"), 2)  # what was measured is kept
        saved = json.loads(next(folder.glob("speed-*.json")).read_text(encoding="utf-8"))
        self.assertEqual((len(saved["results"]), saved["complete"]), (2, False))

    def test_no_server(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["speed", "--url", "http://127.0.0.1:9", "--lang", "en"])
        self.assertEqual(code, 2)
        self.assertIn("Is the model started?", err.getvalue())

    def test_the_key_comes_from_the_environment_only(self):
        with unittest.mock.patch.dict("os.environ", {"BENCH_API_KEY": "secret-for-the-test\r\n"}):
            _, out, _, folder = self.bench("speed", "--steps", "2000")
        self.assertTrue(all(key == "Bearer secret-for-the-test" for _, key in FakeServer.seen))
        self.assertNotIn("secret-for-the-test", out + next(folder.glob("speed-*.json")).read_text(encoding="utf-8"))

    def test_a_short_answer_gives_no_speed(self):
        candidate = openai.create({**config.DEFAULTS["candidate"], "url": self.url})
        result = timing.ask(candidate, Request(prompt="hello", max_tokens=5, temperature=0.4, thinking="off"))
        self.assertIsNone(result["tokens_per_s"])
        self.assertEqual(result["completion_tokens"], 5)


class LinesToShare(unittest.TestCase):
    machine = {"system": "Windows", "system_version": "11", "gpu": [{"name": "Some Card", "vram_gb": 8, "vram_used_mb": 310, "driver": "610.88",
                                                               "power_limit_w": 49, "power_max_w": 65}],
               "ram_gb": 32, "ram_available_gb": 18.5, "cpu": "Some CPU", "power": "battery"}
    result = {"prompt_tokens": 201301, "target": 200000, "first_word_s": 106.4, "total_s": 111.0, "tokens_per_s": 62.7, "fact_found": True}

    def document(self, machine=None, **result):
        return {"bench": {"name": "local-ai-bench", "version": "0.2.0", "trial": "speed", "date": "2026-12-28"},
                "machine": machine or self.machine, "candidate": {"model": "m", "place": "local", "engine": ""}, "note": "",
                "results": [dict(self.result, **result)]}

    def test_in_french(self):
        french, doc = words.load("fr"), self.document()
        lines = results.header(doc, french) + speed.lines(doc, french)
        self.assertEqual(lines[0], "local-ai-bench 0.2.0, speed, 2026-12-28")
        self.assertEqual(lines[1], "Carte : Some Card 8 Go | RAM : 32 Go | Processeur : Some CPU")
        self.assertEqual(lines[2], "Système : Windows 11 | pilote de la carte 610.88 | carte limitée à 49 W (65 W au plus) | 310 Mo de mémoire de la carte utilisés (modèle compris s'il est déjà chargé) | "
                                   "18,5 Go de RAM libres | sur batterie")
        self.assertEqual(lines[-1], "201 301 jetons : premier mot après 1 min 46 s (lecture à 1 892 jetons/s), puis 62,7 jetons/s, fait caché trouvé")

    def test_in_english_with_little_known(self):
        english, doc = words.load("en"), self.document(machine={"gpu": [], "ram_gb": 32, "cpu": "Some CPU"}, first_word_s=3.04)
        lines = results.header(doc, english) + speed.lines(doc, english)
        self.assertEqual(lines[1:3], ["GPU: unknown | RAM: 32 GB | CPU: Some CPU", "Model: m"])
        self.assertIn("first word after 3.0 s (read at 66 217 tokens/s), then 62.7 tokens/s", lines[-1])

    def test_the_reading_speed(self):
        self.assertEqual(speed.reading({"prompt_tokens": 8000, "first_word_s": 0.3, "read_tokens_per_s": 31536}), 31536)
        self.assertEqual(speed.reading({"prompt_tokens": 8000, "first_word_s": 2.0}), 4000)  # a result made before 0.5.0
        english = words.load("en")
        for unknown in ({"prompt_tokens": None}, {"first_word_s": None}):
            doc = self.document(**unknown)
            self.assertNotIn("read", speed.lines(doc, english)[0])
            self.assertIn(" | - | 62.7 | ", speed.table(doc, None, english)[-1])

    def test_messages_exist_in_every_language(self):
        keys = set(words.load("en"))
        for code in words.languages():
            self.assertEqual(set(words.load(code)), keys, code)


if __name__ == "__main__":
    unittest.main()
