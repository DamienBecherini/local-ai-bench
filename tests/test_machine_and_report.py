"""Tests of what is read on the computer, of the settings, and of the report to publish."""
import contextlib
import getpass
import importlib
import io
import json
import platform
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

from localbench import cli, config, machine, report, results, watts, words
from tests.fake import FakeServer, ServerTest
from tests.test_vision import answers


class Machine(unittest.TestCase):
    def test_nvidia_smi(self):
        cards = machine.parse_nvidia_smi("NVIDIA GeForce RTX 5070 Laptop GPU, 8151, 312, 610.88\nNVIDIA RTX A2000, 12282, 0, 552.22")
        self.assertEqual(cards[0], {"name": "NVIDIA GeForce RTX 5070 Laptop GPU", "vram_gb": 8, "vram_used_mb": 312,
                                    "driver": "610.88", "source": "nvidia-smi"})
        self.assertEqual((cards[1]["vram_gb"], cards[1]["vram_used_mb"]), (12, 0))
        self.assertEqual(machine.parse_nvidia_smi("NVIDIA-SMI has failed because it couldn't communicate with the driver."), [])

    def test_the_power_limit_is_the_one_of_a_card_at_work(self):
        rest, work, more = "60.00, 65.00, 0", "49.13, 65.00, 98", "51.04, 65.00, 85"
        parsed = [watts.parse(line) for line in (rest, work, more, more)]
        self.assertEqual(parsed[1], [(49.13, 65.0, 98.0)])
        self.assertEqual(watts.summary(parsed), [{"power_limit_w": 51, "power_max_w": 65}])
        self.assertEqual(watts.summary([watts.parse(rest)]), [{}])  # never at work: nothing is said
        self.assertEqual(watts.summary([watts.parse("[N/A], 65.00, 98")]), [{}])
        self.assertEqual(watts.summary([]), [])
        self.assertEqual(watts.parse('Field "enforced.power.limit" is not a valid field to query.'), [])
        two = watts.parse("475.00, 600.00, 99\n60.00, 170.00, 0")
        self.assertEqual(watts.summary([two]), [{"power_limit_w": 475, "power_max_w": 600}, {}])

    def test_the_power_limit_is_added_to_the_card_of_the_result(self):
        for output, added in (("49.13, 65.00, 98", {"power_limit_w": 49, "power_max_w": 65}), ("60.00, 65.00, 0", {}), ("", {})):
            asked = threading.Event()
            card = machine.card("Some Card", "nvidia-smi")
            with unittest.mock.patch.object(watts, "run", side_effect=lambda *_: asked.set() or output):
                with watts.watched([card]):
                    self.assertTrue(asked.wait(10))
            self.assertEqual(card, {**machine.card("Some Card", "nvidia-smi"), **added})
        by_hand = machine.card("My Card", "given by hand")
        with unittest.mock.patch.object(watts, "run", side_effect=AssertionError("not asked")), watts.watched([by_hand]):
            pass
        self.assertEqual(by_hand, machine.card("My Card", "given by hand"))

    def test_the_power_limit_in_words(self):
        english, card = words.load("en"), machine.card("Some Card", "nvidia-smi", vram_gb=8)
        for known, shown in (({"power_limit_w": 49, "power_max_w": 65}, "GPU limited to 49 W (65 W at most)"),
                             ({"power_limit_w": 49}, "GPU limited to 49 W"), ({}, "")):
            self.assertEqual(results.power_limit({**card, **known}, english), shown)
        self.assertEqual(report.card_row({**card, "power_limit_w": 49}, english), "Some Card, 8 GB, GPU limited to 49 W (nvidia-smi)")
        self.assertEqual(report.card_row(card, english), "Some Card, 8 GB (nvidia-smi)")

    def test_macos(self):
        apple = json.dumps({"SPDisplaysDataType": [{"_name": "Apple M2 Pro", "sppci_model": "Apple M2 Pro"}]})
        self.assertEqual(machine.parse_system_profiler(apple), [machine.card("Apple M2 Pro", "system_profiler")])
        radeon = json.dumps({"SPDisplaysDataType": [{"sppci_model": "AMD Radeon Pro 5500M", "spdisplays_vram": "8 GB"}]})
        self.assertEqual(machine.parse_system_profiler(radeon)[0]["vram_gb"], 8)
        self.assertEqual(machine.parse_system_profiler("not json"), [])
        vm_stat = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:      1000.\nPages inactive:  500.\n"
        self.assertEqual(machine.parse_vm_stat(vm_stat), 1500 * 16384)

    def test_linux(self):
        self.assertEqual(machine.parse_meminfo("MemTotal:       32000000 kB\nMemAvailable:   16000000 kB\n"), (32000000 * 1024, 16000000 * 1024))
        with tempfile.TemporaryDirectory() as folder:
            device = Path(folder) / "card1" / "device"
            device.mkdir(parents=True)
            (device / "vendor").write_text("0x1002\n")
            (device / "device").write_text("0x744c\n")
            (device / "mem_info_vram_total").write_text(str(24 * 2 ** 30) + "\n")
            card = machine.linux_cards(Path(folder))[0]
            self.assertEqual((card["vram_gb"], card["source"]), (24, "linux /sys"))
            supply = Path(folder) / "power" / "AC"
            supply.mkdir(parents=True)
            (supply / "type").write_text("Mains\n")
            (supply / "online").write_text("0\n")
            self.assertEqual(machine.linux_power(Path(folder) / "power"), "battery")
            self.assertIsNone(machine.linux_power(Path(folder) / "nothing"))

    def test_this_computer_is_read_without_naming_its_owner(self):
        found = machine.describe()
        self.assertEqual(set(found), {"system", "system_version", "architecture", "gpu", "ram_gb", "ram_available_gb", "cpu",
                                      "cpu_threads", "power", "python"})
        self.assertGreater(found["ram_gb"], 0)
        text = json.dumps(found).lower()
        for private in (getpass.getuser(), platform.node()):
            if len(private) > 3:
                self.assertNotIn(private.lower(), text)
        self.assertEqual(machine.describe("My Card 16 GB")["gpu"], [machine.card("My Card 16 GB", "given by hand")])


class Settings(unittest.TestCase):
    def load(self, text, given=None):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bench.toml"
            path.write_text(text, encoding="utf-8")
            return config.load(str(path), {"speed": {"steps": [2000], "pause": 0}}, given or {})

    def test_defaults_then_file_then_command_line(self):
        settings = self.load('[candidate]\nurl = "http://127.0.0.1:1234"\nmodel = "from-file"\n[speed]\npause = 5\n',
                             {"candidate": {"model": "from-command-line"}})
        self.assertEqual((settings["candidate"]["url"], settings["candidate"]["model"]), ("http://127.0.0.1:1234", "from-command-line"))
        self.assertEqual(settings["speed"], {"steps": [2000], "pause": 5})
        self.assertEqual(settings["candidate"]["key_env"], "BENCH_API_KEY")

    def test_a_file_saved_by_windows_powershell_is_read(self):
        """`Out-File -Encoding utf8` of Windows PowerShell 5.1 starts the file with a mark that TOML refuses."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bench.toml"
            path.write_bytes(b"\xef\xbb\xbf" + 'note = "caf\u00e9"\n'.encode("utf-8"))
            self.assertEqual(config.load(str(path), {}, {})["note"], "caf\u00e9")

    def test_what_a_file_makes_the_bench_run_or_send_is_worth_showing(self):
        """A settings file received from somebody can name a program to run and the variable whose content is sent."""
        held = {"note": "nothing to show", "candidate": {"url": "https://example.org", "key_env": "AWS_SECRET_ACCESS_KEY", "model": "m"},
                "sandbox": {"command": ["powershell", "-c", "anything"], "memory": "8g"}, "agent": {"adapter": "opencode", "context": 8192}}
        self.assertEqual(config.worth_showing(held), [("candidate.url", "https://example.org"), ("candidate.key_env", "AWS_SECRET_ACCESS_KEY"),
                                                      ("sandbox.command", ["powershell", "-c", "anything"])])
        self.assertEqual(config.worth_showing({"candidate": "not a table", "speed": {"steps": [1]}}), [])

    def test_a_text_is_made_safe_to_print(self):
        self.assertEqual(words.printable("a\x1b[31mred\x07\n\tb" + "\u202e" + "c", 12), "a [31mred b")
        self.assertEqual(words.printable(["wsl", "-e"]), "['wsl', '-e']")

    def test_a_thinking_level_is_replaced_whole_and_the_others_stay(self):
        settings = self.load('[candidate.thinking]\noff = { reasoning_effort = "none" }\nhigh = { reasoning_effort = "high" }\n')
        self.assertEqual(settings["candidate"]["thinking"], {"off": {"reasoning_effort": "none"}, "low": {"reasoning_effort": "low"},
                                                             "medium": {"reasoning_effort": "medium"}, "high": {"reasoning_effort": "high"}})
        self.assertEqual(config.DEFAULTS["candidate"]["thinking"]["off"], {"chat_template_kwargs": {"enable_thinking": False}})

    def test_the_example_file_is_the_defaults(self):
        trials = {name: importlib.import_module(f"localbench.trials.{name}").DEFAULTS for name in cli.TRIALS}
        example = Path(__file__).parent.parent / "bench.example.toml"
        adapters = {kind: {**importlib.import_module(f"localbench.{cli.FOLDERS[kind]}.{config.DEFAULTS[kind]['adapter']}").DEFAULTS,
                           **config.DEFAULTS[kind]} for kind in cli.FOLDERS}  # each adapter file holds its own defaults
        self.assertEqual(config.load(str(example), {}, {}), config.merge(config.merge(config.DEFAULTS, trials), adapters))


class Report(ServerTest):
    def test_one_page_from_the_results_of_a_folder(self):
        FakeServer.answers = answers()
        _, _, _, folder = self.bench("speed", "--steps", "2000,8000", "--engine", "fake engine 1.0", "--gpu", "Test Card 16 GB")
        self.bench("vision", "--engine", "fake engine 1.0", "--gpu", "Test Card 16 GB", "--note", "browser open", folder=folder)
        code, out, err, _ = self.bench_report(folder)
        self.assertEqual((code, err), (0, ""))
        page = next(folder.glob("report-*.md")).read_text(encoding="utf-8")
        self.assertIn(page.strip(), out)
        for expected in ("# local-ai-bench: Test Card 16 GB, fake-model", "## Computer", "| Graphics card | Test Card 16 GB (given by hand) |",
                         "| Engine | fake engine 1.0 |", "| Reached through | adapter openai, on this computer |",
                         "## Speed with a growing context", "## Reading documents (images)", "| **Total** | **32 / 32** | **32 / 32** ",
                         "Note: browser open", "Everything here is checked by program", "Columns marked (ref.): NVIDIA GeForce RTX 5070 Laptop GPU 8 GB"):
            self.assertIn(expected, page)
        self.assertIn("| 3.6 s | 587 | 92.5 | found |", page)  # the reference run, next to the numbers of this computer

    def bench_report(self, folder):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["report", "--output", str(folder), "--lang", "en"])
        return code, out.getvalue(), err.getvalue(), folder

    def test_no_result_yet(self):
        with tempfile.TemporaryDirectory() as folder:
            code, _, err, _ = self.bench_report(folder)
        self.assertEqual(code, 1)
        self.assertIn("Run a trial first", err)

    def test_the_latest_result_of_each_trial_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, date, time in (("a", "2026-12-27", "10:00"), ("b", "2026-12-28", "09:00"), ("c", "2026-12-28", "08:00")):
                (Path(folder) / f"speed-{name}.json").write_text(json.dumps({"bench": {"trial": "speed", "date": date, "time": time}, "note": name}))
            (Path(folder) / "other.json").write_text('{"not": "a result"}')
            self.assertEqual(results.latest(Path(folder))["speed"]["note"], "b")

    def test_a_trial_on_another_model_is_flagged(self):
        speed_doc = results.read(report.REFERENCE / "speed.json")
        other = json.loads(json.dumps(speed_doc))
        other["bench"].update(trial="vision", date="2026-12-29")
        other["candidate"]["model"] = "another-model"
        other["settings"], other["results"] = {"data": "fr-1"}, []
        page = "\n".join(report.build({"speed": speed_doc, "vision": other}, {}, words.load("en")))
        self.assertIn("another computer or model than the one above", page)

    def test_the_reference_run_made_the_same_way_is_the_one_shown(self):
        runs = report.references()["office"]
        windows = next(run for run in runs if run["sandbox"]["adapter"] == "appcontainer")
        self.assertIs(report.closest(windows, runs), windows)
        self.assertIs(report.closest(runs[0], runs), runs[0])
        thinking_more = json.loads(json.dumps(runs[0]))
        thinking_more["settings"]["thinking"] = "medium"
        self.assertEqual(report.closest(thinking_more, runs)["settings"]["thinking"], "medium")
        self.assertIsNone(report.closest(windows, []))

    def test_a_report_in_french_says_the_criteria_and_the_sandbox_in_french(self):
        runs = report.references()["office"]
        windows = next(run for run in runs if run["sandbox"]["adapter"] == "appcontainer")
        page = "\n".join(report.build({"office": windows}, {"office": runs[0]}, words.load("fr")))
        for expected in ("rien d'autre dans le dossier (1/3)", "réseau aucun ; fichiers son propre dossier, rien de la personne",
                         "Bac à sable : appcontainer ici, docker dans la mesure de référence."):
            self.assertIn(expected, page)
        for english in ("nothing else in the folder", "its own folder", "no file that was not asked for", "network none"):
            self.assertNotIn(english, page)
        self.assertIn("nothing else in the folder (1/3)", "\n".join(report.build({"office": windows}, {}, words.load("en"))))


if __name__ == "__main__":
    unittest.main()
