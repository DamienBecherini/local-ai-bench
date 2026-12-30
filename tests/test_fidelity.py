"""Tests of the fidelity trial against a fake local server."""
import contextlib
import importlib
import io
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from localbench import cli, trials, words
from localbench.ports import SettingsError
from localbench.trials import fidelity
from tests.fake import FakeServer, ServerTest, likely_words

DATA = fidelity.load(fidelity.DEFAULTS["data"])
SENT = "8bbf90b87ad7"  # what the set mix-1 sends, frozen: two results compare only when they were asked the same questions


def logs(**chances) -> dict:
    """A list of likely words as a result holds it, from probabilities."""
    return fidelity.distribution([(word, math.log(chance)) for word, chance in chances.items()])


class TheTexts(unittest.TestCase):
    def test_the_set_is_whole(self):
        self.assertEqual((len(DATA["texts"]), len(DATA["cases"]), len({text["id"] for text in DATA["texts"]})), (40, 200, 40))
        families = [text["category"] for text in DATA["texts"]]
        self.assertEqual({family: families.count(family) for family in dict.fromkeys(families)},
                         {"French": 8, "English": 7, "code": 7, "structured data": 6, "amounts and dates": 6, "other languages": 6})
        for text in DATA["texts"]:
            starts = [case["prompt"].removeprefix(DATA["instruction"] + "\n\n") for case in DATA["cases"] if case["id"] == text["id"]]
            self.assertEqual(len(set(starts)), 5, text["id"])  # five different places
            for start in starts:
                self.assertTrue(text["text"].startswith(start) and 0 < len(start) < len(text["text"]), text["id"])
                self.assertEqual(start, start.rstrip(), text["id"])

    def test_what_is_sent_did_not_change(self):
        self.assertEqual(DATA["prompts"], SENT, "the texts, the instruction or the cuts of mix-1 changed: results already made "
                                                "no longer compare. A change goes into a new set (mix-2).")

    def test_a_text_is_cut_before_a_word_or_a_sign(self):
        self.assertEqual([fidelity.cut("One, two: three four.", percent) for percent in (0, 20, 50, 90)], ["", "One", "One, two", "One, two: three four"])

    def test_every_family_has_its_name_in_every_language(self):
        for code in set(words.languages()) - {"en"}:
            table = words.load(code)["said"]
            self.assertEqual([text["category"] for text in DATA["texts"] if text["category"] not in table and text["category"] != "code"], [], code)

    def test_a_set_of_texts_is_a_folder_of_data(self):
        for name in ("nothing", "../fidelity/mix-1", "mix-1/texts.json"):
            with self.assertRaises(SettingsError):
                fidelity.load(name)


class TheMeasure(unittest.TestCase):
    def test_words_that_read_the_same_are_one_and_the_likeliest_comes_first(self):
        top = fidelity.distribution([("b", math.log(0.2)), ("a", math.log(0.3)), ("b", math.log(0.25)), ("c", float("-inf")), ("d", float("nan"))])
        self.assertEqual(list(top), ["b", "a"])
        self.assertAlmostEqual(math.exp(top["b"]), 0.45, places=4)

    def test_one_position_against_its_reference(self):
        theirs, mine = logs(a=0.5, b=0.3, c=0.1), logs(a=0.4, b=0.4, d=0.1)
        expected = 0.5 * math.log(0.5 / 0.4) + 0.3 * math.log(0.3 / 0.4) + 0.2 * math.log(0.2 / 0.2)  # a, b, and everything else
        found = fidelity.compare(mine, theirs)
        self.assertEqual((found["same"], found["covered"]), (True, 0.8))
        self.assertAlmostEqual(found["kl"], expected, places=4)
        self.assertEqual(fidelity.compare(theirs, theirs), {"same": True, "kl": 0.0, "covered": 0.9})

    def test_the_divergence_is_a_lower_bound(self):
        """Counted word by word on the same two lists, the divergence is larger than with the words grouped."""
        theirs, mine = {"a": 0.5, "b": 0.3, "c": 0.15, "d": 0.05}, {"a": 0.4, "b": 0.4, "c": 0.05, "d": 0.15}
        whole = sum(chance * math.log(chance / mine[word]) for word, chance in theirs.items())
        grouped = fidelity.compare(logs(a=0.4, b=0.4), logs(a=0.5, b=0.3))["kl"]  # c and d fell out of both lists
        self.assertLess(grouped, whole)
        self.assertGreater(grouped, 0)

    def test_two_lists_with_nothing_in_common(self):
        found = fidelity.compare(logs(x=0.6, y=0.3), logs(a=0.5, b=0.4))
        self.assertEqual(found, {"same": False, "kl": 0.0, "covered": 0.0})  # covered says that nothing was looked at

    def test_the_margin_is_the_same_on_every_computer(self):
        by_text = [[0.01, 0.02, 0.03], [0.5, 0.4], [0.0, 0.0, 0.1], [0.2]]
        low, high = fidelity.interval(by_text)
        mean = sum(value for text in by_text for value in text) / 9
        self.assertTrue(0 <= low < mean < high <= 0.5)
        self.assertEqual((low, high), fidelity.interval(by_text))
        self.assertEqual(fidelity.interval([[0.25, 0.25]]), (0.25, 0.25))


class FidelityTest(ServerTest):
    def bench(self, trial, *arguments, folder=None, beta=("--beta",)):
        """The trial is in beta: every test asks for it in so many words, but those that say what happens without."""
        return super().bench(trial, *(beta if trial == "fidelity" else ()), *arguments, folder=folder)

    def result(self, folder) -> Path:
        return next(Path(folder).glob("fidelity-*.json"))

    def reference(self) -> Path:
        """A first run, kept as the reference in a folder of its own."""
        _, _, _, folder = self.bench("fidelity", "--engine", "fake engine, 8 bits")
        kept = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, kept, True)
        return Path(shutil.copy(self.result(folder), kept / "somebody-private-reference.json"))

    def test_a_beta_trial_is_off_until_it_is_asked_for(self):
        self.assertTrue(fidelity.BETA)
        code, out, err, folder = self.bench("fidelity", beta=())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("fidelity is a beta trial, off by default", err)
        self.assertIn("--beta", err)
        self.assertEqual((len(FakeServer.seen), list(folder.glob("*"))), (0, []))  # said before anything is sent
        settings = folder / "settings.toml"
        settings.write_text("beta = true\n", encoding="utf-8")
        code, out, err, _ = self.bench("fidelity", "--config", str(settings), beta=())
        self.assertEqual((code, err), (0, ""))
        self.assertIn(", fidelity, ", out)
        self.assertIn("\nBeta trial: its method is not settled.", out)  # in what the person shares
        settings.write_text('beta = "yes"\n', encoding="utf-8")
        code, _, err, _ = self.bench("fidelity", "--config", str(settings), beta=())
        self.assertEqual(code, 2)
        self.assertIn("beta is true or false", err)

    def test_the_other_trials_are_not_in_beta(self):
        self.assertEqual([name for name in cli.TRIALS if trials.beta(importlib.import_module(f"localbench.trials.{name}"))], ["fidelity"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["speed", "--beta"])  # the option exists only where it means something

    def test_a_run_alone_records_and_compares_nothing(self):
        code, out, err, folder = self.bench("fidelity")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("fr-letter: 5 of 5 positions measured", out)
        self.assertIn("200 of 200 positions measured in 40 texts (mix-1), the 20 likeliest first words kept at each\nNo reference given", out)
        saved = json.loads(self.result(folder).read_text(encoding="utf-8"))
        self.assertEqual(saved["settings"], {"data": "mix-1", "prompts": SENT, "texts": 40, "positions": 200, "top": 20,
                                             "temperature": 0, "thinking": "off"})
        self.assertEqual((saved["complete"], len(saved["results"]), saved["judge"]), (True, 200, None))
        first = saved["results"][0]
        self.assertEqual((first["id"], first["category"], first["cut"], len(first["top"]), "kl" in first), ("fr-letter", "French", 30, 20, False))
        self.assertEqual(first["top"], fidelity.distribution(likely_words(DATA["cases"][0]["prompt"])))

    def test_the_question_asks_for_one_token_and_its_probabilities(self):
        self.bench("fidelity")
        self.assertEqual(len(FakeServer.seen), 200)
        body, _ = FakeServer.seen[0]
        self.assertEqual(body["messages"], [{"role": "user", "content": DATA["cases"][0]["prompt"]}])
        self.assertTrue(body["messages"][0]["content"].startswith("Continue the text below"))
        self.assertEqual((body["stream"], body["logprobs"], body["top_logprobs"], body["max_tokens"], body["temperature"]), (False, True, 20, 1, 0))
        self.assertEqual((body["chat_template_kwargs"], "stream_options" in body), ({"enable_thinking": False}, False))

    def test_the_same_file_against_itself(self):
        reference = self.reference()
        code, out, err, folder = self.bench("fidelity", "--reference", str(reference))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Compared with: fake-model, fake engine, 8 bits, 20", out)
        self.assertIn("Same first word at 200 of 200 positions (100.0 %)", out)
        self.assertIn("mean 0.0000 nat, between 0.0000 and 0.0000 when the texts are drawn again (1000 draws, 95 %) | compared on 90.0 %", out)
        saved = self.result(folder).read_text(encoding="utf-8")
        self.assertNotIn("somebody-private", saved + out)  # the path of the reference names a folder of the person

    def test_another_file_of_the_same_model(self):
        reference = self.reference()
        FakeServer.variant = "4 bits"
        code, out, err, folder = self.bench("fidelity", "--reference", str(reference))
        self.assertEqual((code, err), (0, ""))
        saved = json.loads(self.result(folder).read_text(encoding="utf-8"))
        total = fidelity.summary(saved)
        self.assertEqual((total["compared"], len(total["families"])), (200, 6))
        self.assertTrue(0 < total["same"] < 200)
        self.assertTrue(0 < total["low"] < total["kl"] < total["high"])
        self.assertIn(f"Same first word at {total['same']} of 200 positions", out)
        self.assertIn(f"  other languages: same first word {total['families']['other languages']['same']}/30, divergence 0.", out)
        self.assertTrue(saved["settings"]["reference"].startswith("fake-model, fake engine, 8 bits, 20"))
        french = fidelity.lines(saved, words.load("fr"))
        self.assertTrue(french[1].startswith("Comparé à : fake-model"))
        self.assertIn("  montants et dates : même premier mot ", "\n".join(french))
        report_out = io.StringIO()
        with contextlib.redirect_stdout(report_out):
            self.assertEqual(cli.main(["report", "--output", str(folder), "--lang", "en"]), 0)
        page = report_out.getvalue()
        for expected in ("## Fidelity to a reference file of the same model (beta)\n", "\nBeta trial: its method is not settled.", "| Texts | Positions compared | Same first word | Divergence (KL, lower bound) |",
                         f"| **Total** | **200** | **{total['same']}** | **{total['kl']:.4f}** |", "Everything here is checked by program"):
            self.assertIn(expected, page)

    def test_a_server_that_gives_no_probabilities(self):
        FakeServer.gives_probabilities = False
        code, out, err, folder = self.bench("fidelity")
        self.assertEqual(code, 1)
        self.assertIn("fidelity cannot be measured here", err)
        self.assertEqual((len(FakeServer.seen), list(folder.glob("*"))), (1, []))  # one question was enough to know

    def test_a_position_without_probabilities_is_not_compared(self):
        reference = self.reference()
        silent = DATA["cases"][7]["prompt"]
        FakeServer.next_words = lambda text: likely_words(text)[:1 if text == silent else 20]
        code, out, _, _ = self.bench("fidelity", "--reference", str(reference))
        self.assertEqual(code, 0)
        self.assertIn("199 of 200 positions measured", out)
        self.assertIn("Same first word at 199 of 199 positions", out)
        self.assertIn("  1 positions not compared", out)

    def test_a_server_that_refuses_the_question(self):
        FakeServer.limit = 10
        code, _, err, folder = self.bench("fidelity")
        self.assertEqual(code, 1)
        self.assertIn("The server refused a question that asks for the probabilities", err)
        self.assertEqual(list(folder.glob("*")), [])

    def test_a_reference_that_cannot_be_one(self):
        reference = self.reference()
        _, _, _, folder = self.bench("speed", "--steps", "2000")
        other_texts = json.loads(reference.read_text(encoding="utf-8"))
        other_texts["settings"]["prompts"] = "000000000000"
        changed = reference.with_name("changed.json")
        changed.write_text(json.dumps(other_texts), encoding="utf-8")
        seen = len(FakeServer.seen)
        for path, message in ((next(folder.glob("speed-*.json")), "is not a result of the fidelity trial"),
                              (reference.with_name("nothing.json"), "is not a result of the fidelity trial"),
                              (changed, "was made with other texts")):
            code, _, err, _ = self.bench("fidelity", "--reference", str(path))
            self.assertEqual(code, 2, path.name)
            self.assertIn(message, err)
            self.assertNotIn("somebody", err.replace(path.name, ""))  # the file is named, not its folder
        self.assertEqual(len(FakeServer.seen), seen)  # said before the first question


if __name__ == "__main__":
    unittest.main()
