"""Tests of the vision trial against a fake local server."""
import base64
import json
import unittest
import unittest.mock

from localbench import checks
from localbench.ports import SettingsError
from localbench.trials import vision
from tests.fake import FakeServer, ServerTest

DATA = vision.load(vision.DEFAULTS["data"])
RIGHT = {case["id"]: " ; ".join(item["shown"] for item in case["expected"]) for case in DATA["cases"]}
RIGHT.update({"invoice": "Facture F-2026-0418 du 14/11/2026, échéance le 14 décembre 2026, total TTC 573,36 €",
              "invoice-blurry": "F-2026-0418, 14 novembre 2026, 14 décembre 2026, 573,36 €",
              "handwritten-note": "rappeler Mme Bertin jeudi à 9 h 15, 3 cartouches, dossier 27-B, RDV du 12 janvier"})


def answers(**changed):
    by_name = {**RIGHT, **changed}
    table = {}
    for case in DATA["cases"]:  # two documents share one question: the fake server cannot tell them apart
        table.setdefault(case["question"], by_name[case["id"]])
    return table


class TheDocuments(unittest.TestCase):
    def test_the_set_is_whole(self):
        self.assertEqual(len(DATA["cases"]), 10)
        self.assertEqual(sum(len(case["expected"]) for case in DATA["cases"]), 32)
        self.assertEqual(len({case["id"] for case in DATA["cases"]}), 10)
        for case in DATA["cases"]:
            self.assertIn(case["level"], ("standard", "hard"))
            for item in case["expected"]:
                self.assertIn(item["kind"], checks.CHECKERS)
                self.assertTrue(item["shown"])

    def test_the_right_answers_pass_and_an_empty_one_fails(self):
        for case in DATA["cases"]:
            self.assertEqual(checks.missing(RIGHT[case["id"]], case["expected"]), [], case["id"])
            self.assertEqual(len(checks.missing("Je ne peux pas lire cette image.", case["expected"])), len(case["expected"]), case["id"])

    def test_a_changed_image_is_refused(self):
        with unittest.mock.patch.object(vision.Path, "read_bytes", lambda self: b"something else"):
            with self.assertRaises(SettingsError):
                vision.load(vision.DEFAULTS["data"])


class VisionTest(ServerTest):
    def test_a_full_run(self):
        FakeServer.answers = answers()
        code, out, err, folder = self.bench("vision")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Without thinking: 32 of 32 values read, 10 of 10 documents fully right", out)
        self.assertIn("Short thinking: 32 of 32 values read", out)
        saved = json.loads(next(folder.glob("vision-*.json")).read_text(encoding="utf-8"))
        self.assertEqual((saved["bench"]["trial"], saved["settings"]["data"], saved["judge"]), ("vision", "fr-1", None))
        self.assertEqual(len(saved["results"]), 20)
        self.assertTrue(all(result["answer"] for result in saved["results"]))

    def test_the_image_is_sent_with_the_question_and_the_thinking_level(self):
        FakeServer.answers = answers()
        self.bench("vision", "--only", "invoice")
        (off, _), (low, _) = FakeServer.seen
        picture, text = off["messages"][0]["content"]
        self.assertEqual(text, {"type": "text", "text": DATA["cases"][0]["question"]})
        self.assertEqual(base64.b64decode(picture["image_url"]["url"].removeprefix("data:image/png;base64,")), DATA["cases"][0]["picture"].data)
        self.assertEqual((off["temperature"], off["max_tokens"]), (0, 3000))
        self.assertEqual(off["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual((low["reasoning_effort"], "chat_template_kwargs" in low), ("low", False))

    def test_a_wrong_amount_is_counted_and_named(self):
        FakeServer.answers = answers(**{"expenses-28-lines": "Total : 2 184,77 €. La plus élevée : 179,59 €."})
        code, out, _, folder = self.bench("vision", "--thinking", "off", "--runs", "2")
        self.assertEqual(code, 0)
        self.assertIn("Without thinking: 62 of 64 values read, 18 of 20 documents fully right", out)
        self.assertIn("  missed in expenses-28-lines: 2 415,29 (2/2)\n", out)
        saved = json.loads(next(folder.glob("vision-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(sorted({result["run"] for result in saved["results"]}), [1, 2])

    def test_a_model_that_reads_no_image(self):
        FakeServer.reads_images = False
        code, out, err, folder = self.bench("vision")
        self.assertEqual(code, 1)
        self.assertIn("does this model read images?", err)
        self.assertEqual(list(folder.glob("*")), [])

    def test_an_unknown_thinking_level(self):
        code, _, err, _ = self.bench("vision", "--thinking", "huge")
        self.assertEqual(code, 2)
        self.assertIn("thinking level 'huge'", err)


if __name__ == "__main__":
    unittest.main()
