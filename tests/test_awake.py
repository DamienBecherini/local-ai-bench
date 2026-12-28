"""The computer is kept awake while a trial runs, and the usual behaviour is given back whatever happens."""
import platform
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from localbench import awake
from tests.fake import ServerTest


class Asked:
    """A way that works, for a test: remembers what was asked and what was given back."""

    def __init__(self):
        self.said = []

    def __call__(self):
        self.said.append("asked")
        return lambda: self.said.append("given back")


def way(function):
    return unittest.mock.patch.dict(awake.WAYS, {platform.system(): function})


class KeptAwake(unittest.TestCase):
    def test_the_usual_behaviour_is_given_back_at_the_end_even_after_an_error(self):
        asked = Asked()
        with way(asked), self.assertRaises(ZeroDivisionError):
            with awake.kept() as kept:
                self.assertEqual((kept, asked.said), (True, ["asked"]))
                1 / 0
        self.assertEqual(asked.said, ["asked", "given back"])

    def test_a_system_without_a_way_or_a_way_that_fails_is_said_and_stops_nothing(self):
        def fails():
            raise OSError("no such program")
        with way(fails), awake.kept() as kept:
            self.assertFalse(kept)
        with unittest.mock.patch.dict(awake.WAYS, clear=True), awake.kept() as kept:
            self.assertFalse(kept)

    def test_a_helper_program_holds_the_request_until_it_is_given_back(self):
        release = awake.helper([sys.executable, "-c", "import time; time.sleep(60)"])
        release()
        with self.assertRaises(OSError):  # a helper that cannot do its work stops at once: not counted as kept
            awake.helper([sys.executable, "-c", "raise SystemExit(1)"])
        with self.assertRaises(OSError):
            awake.helper(["a-program-that-does-not-exist"])

    def test_under_wsl_the_bench_says_it_cannot(self):
        with unittest.mock.patch("platform.release", return_value="6.6.87.2-microsoft-standard-WSL2"), self.assertRaises(OSError):
            awake.linux()

    @unittest.skipUnless(platform.system() == "Windows", "the way of Windows")
    def test_windows_agrees(self):
        with awake.kept() as kept:
            self.assertTrue(kept)

    def test_a_helper_ends_with_the_bench_even_killed(self):
        """What each helper is told: to stop when this process ends. Nothing stays awake behind a bench that was killed."""
        started = []
        fake = unittest.mock.Mock(wait=unittest.mock.Mock(side_effect=subprocess.TimeoutExpired("x", 1)))
        with unittest.mock.patch("subprocess.Popen", side_effect=lambda command, **_: started.append(command) or fake), \
                unittest.mock.patch("platform.release", return_value="6.8.0-generic"), unittest.mock.patch("os.getpid", return_value=4242):
            awake.macos()
            awake.linux()
        self.assertEqual(started[0], ["caffeinate", "-d", "-i", "-w", "4242"])
        self.assertEqual(started[1][-4:], ["tail", "--pid=4242", "-f", "/dev/null"])
        self.assertIn("--what=idle:sleep", started[1])


class DuringATrial(ServerTest):
    def test_a_trial_says_whether_the_computer_is_kept_awake(self):
        asked = Asked()
        with way(asked):
            code, out, err, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual((code, asked.said), (0, ["asked", "given back"]))
        self.assertIn("The computer and its screen are kept awake until the trial ends.", out)
        with unittest.mock.patch.dict(awake.WAYS, clear=True):
            code, out, err, _ = self.bench("speed", "--steps", "2000")
        self.assertEqual(code, 0)  # the trial runs all the same
        self.assertIn("The bench could not keep this computer awake", err)

    def test_the_person_may_ask_the_bench_not_to_try(self):
        asked = Asked()
        with tempfile.TemporaryDirectory() as folder, way(asked):
            settings = Path(folder) / "bench.toml"
            settings.write_text("awake = false\n", encoding="utf-8")
            code, out, err, _ = self.bench("speed", "--steps", "2000", "--config", str(settings))
        self.assertEqual((code, asked.said), (0, []))
        self.assertNotIn("awake", out + err)
