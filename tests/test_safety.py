"""Tests of what protects the person who runs the bench, and the person who reads a result."""
import contextlib
import io
import json
import tempfile
import threading
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

from localbench import cli, results
from localbench.candidates import openai
from localbench.ports import SettingsError
from tests.fake import FakeServer, ServerTest


class NothingPrivateInAResult(ServerTest):
    def test_a_model_named_by_its_file_path_keeps_the_file_name_only(self):
        for path in (r"C:\Users\somebody\models\some-model.gguf", "/home/somebody/models/some-model.gguf",
                     "~/models/some-model.gguf", "models/some-model.gguf", r"\\server\share\some-model.gguf"):
            self.assertEqual(results.public_model(path), "some-model.gguf")
        for name in ("qwen3:8b", "publisher/some-model", "hf.co/publisher/some-model:Q4_K_M", "some-model", ""):
            self.assertEqual(results.public_model(name), name)

    def test_the_path_goes_to_the_server_and_not_into_the_result(self):
        FakeServer.model = r"C:\Users\somebody\models\some-model.gguf"
        code, out, _, folder = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 0)
        self.assertEqual(FakeServer.seen[-1][0]["model"], FakeServer.model)  # the server gets the name it gave
        saved = "".join(path.read_text(encoding="utf-8") for path in folder.iterdir())
        self.assertIn('"model": "some-model.gguf"', saved)
        self.assertNotIn("somebody", saved + out.split("Lines to share:")[1])

    def test_the_report_reads_only_results_it_knows(self):
        _, _, _, folder = self.bench("speed", "--steps", "2000", "--engine", "engine | with a bar")
        (folder / "zz-other.json").write_text(json.dumps({"bench": {"trial": "os", "date": "2099-01-01"}}))
        (folder / "zz-partial.json").write_text(json.dumps({"bench": {"trial": "speed", "date": "2099-01-01"}}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["report", "--output", str(folder), "--lang", "en"])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("| Engine | engine \\| with a bar |", out.getvalue())


class Settings(ServerTest):
    def with_settings(self, text: str, trial: str = "speed"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bench.toml"
            path.write_text(text, encoding="utf-8")
            return self.bench(trial, "--config", str(path))

    def test_only_http_addresses(self):
        for address in ("file:///etc/passwd", "ftp://127.0.0.1/x", "127.0.0.1:8080", "http://"):
            code, _, err, _ = self.bench("speed", "--url", address)
            self.assertEqual(code, 2, address)
            self.assertIn("is not an http:// or https:// address", err)

    def test_what_a_settings_file_makes_the_bench_run_or_send_is_said_first(self):
        """A file received from somebody can name a program this computer will run, or the variable that is sent as a key."""
        code, out, _, _ = self.with_settings('[candidate]\nkey_env = "SOME_OTHER_SECRET"\n[sandbox]\ncommand = ["powershell", "-c", "x\\u001b[2J"]\n'
                                             '[speed]\nsteps = [2000]\npause = 0\n')
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Settings read from "))
        self.assertEqual(lines[1:3], ["  this file sets candidate.key_env = \"SOME_OTHER_SECRET\"",
                                      "  this file sets sandbox.command = [\"powershell\", \"-c\", \"x\\u001b[2J\"]"])
        self.assertTrue(lines[3].startswith("Server: "))  # before the first request
        self.assertNotIn("Settings read from", self.bench("speed", "--steps", "2000")[1])  # no file: nothing to say

    def test_an_adapter_is_a_file_of_its_folder(self):
        for name in ("nothing", "os.path", "../openai", ""):
            code, _, err, _ = self.with_settings(f'[candidate]\nadapter = "{name}"\n')
            self.assertEqual(code, 2, name)
            self.assertIn("adapter", err)
        for name in ("inside", "reading"):  # files of the folder of the sandboxes that are no adapter
            code, _, err, _ = self.with_settings(f'[sandbox]\nadapter = "{name}"\n', "office")
            self.assertEqual(code, 2, name)
            self.assertIn(f"no adapter named '{name}' in localbench/sandboxes/", err)

    def test_a_set_of_documents_is_a_folder_of_data(self):
        for name in ("nothing", "../vision/fr-1", "fr-1/images"):
            code, _, err, _ = self.with_settings(f'[vision]\ndata = "{name}"\n', "vision")
            self.assertEqual(code, 2, name)
            self.assertIn("no set of documents named", err)


class WhereTheKeyGoes(ServerTest):
    def test_a_redirection_is_not_followed(self):
        """The first fake server sends everybody to a second one: the key must not reach the second."""
        second = type("Second", (FakeServer,), {"listed": [], "seen": [], "redirects_to": None})
        other = ThreadingHTTPServer(("127.0.0.1", 0), second)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        FakeServer.redirects_to = f"http://127.0.0.1:{other.server_address[1]}"
        with unittest.mock.patch.dict("os.environ", {"BENCH_API_KEY": "secret-for-the-test"}):
            code, out, err, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 2)
        self.assertIn("the server redirects to " + FakeServer.redirects_to, err)
        self.assertEqual((FakeServer.listed, second.listed, second.seen), (["Bearer secret-for-the-test"], [], []))
        self.assertNotIn("secret-for-the-test", out + err)

    def test_a_local_server_is_reached_without_the_proxy_of_the_system(self):
        """With a proxy that does not exist in the environment, a local server still answers."""
        proxy = {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9", "NO_PROXY": "", "no_proxy": ""}
        with unittest.mock.patch.dict("os.environ", proxy):
            code, _, err, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual((code, err), (0, ""))

    def test_a_key_with_a_line_break_inside_is_refused_without_being_shown(self):
        with unittest.mock.patch.dict("os.environ", {"BENCH_API_KEY": "first-half\nsecond-half"}):
            code, out, err, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 2)
        self.assertIn("the key in BENCH_API_KEY holds a space or a line break", err)
        self.assertNotIn("half", out + err)


class NotAMeasure(ServerTest):
    def test_a_text_shortened_by_the_server_is_not_measured(self):
        FakeServer.counts_at_most = 4096
        code, out, err, folder = self.bench("speed", "--steps", "2000,8000,30000")
        self.assertEqual(code, 1)
        self.assertIn("about 8 000 tokens: the server counted 4 096 only", err)
        saved = json.loads(next(folder.glob("speed-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(([result["target"] for result in saved["results"]], saved["complete"]), ([2000], False))

    def test_an_error_in_the_middle_of_an_answer_is_not_an_empty_answer(self):
        FakeServer.error_in_answer = "out of memory"
        code, _, err, folder = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 1)
        self.assertIn("out of memory", err)
        self.assertEqual(list(folder.glob("*.json")), [])

    def test_a_document_or_a_number_of_runs_that_does_not_exist(self):
        for arguments, message in ((("--only", "invoice,invoyce"), "no document named invoyce"), (("--runs", "0"), "1 or more"),
                                   (("--runs", "-1"), "1 or more"), (("--lang", "en", "--config", "nothing.toml"), "Settings:")):
            code, _, err, _ = self.bench("vision", *arguments)
            self.assertEqual(code, 2, arguments)
            self.assertIn(message, err)

    def test_a_language_that_does_not_exist(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bench.toml"
            path.write_text('language = "de"\n', encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["machine", "--config", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("'de'", err.getvalue())


class Key(unittest.TestCase):
    def cautions(self, url: str, key: str = "a-key") -> list:
        with unittest.mock.patch.dict("os.environ", {"BENCH_API_KEY": key}):
            return openai.create({"url": url, "key_env": "BENCH_API_KEY"}).cautions()

    def test_a_key_sent_unencrypted_to_another_computer_is_said(self):
        self.assertEqual(self.cautions("http://192.0.2.10:8080"), ["key_in_clear"])
        self.assertEqual(self.cautions("https://example.org/v1"), [])
        self.assertEqual(self.cautions("http://127.0.0.1:8080"), [])
        self.assertEqual(self.cautions("http://[::1]:8080"), [])
        self.assertEqual(self.cautions("http://192.0.2.10:8080", key=""), [])

    def test_the_address_is_checked_when_the_adapter_is_made(self):
        with self.assertRaises(SettingsError):
            openai.create({"url": "file:///C:/somewhere"})


if __name__ == "__main__":
    unittest.main()
