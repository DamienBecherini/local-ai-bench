"""Tests of the Windows sandbox (localbench/sandboxes/appcontainer.py).

The first classes call no Windows function and run everywhere. The last one starts real programs in the
sandbox: it needs Windows and the sandbox built (python -m localbench.sandboxes.appcontainer), and is skipped
otherwise. It does not need the administrator step ("path"): only OpenCode does.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

from localbench.candidates import openai
from localbench.sandboxes import appcontainer, taskkill
from localbench.sandboxes.reading import watch
from tests.fake import ServerTest

SID = "S-1-15-2-11-22-33"
OTHER = "S-1-15-2-44-55-66"
BUILT = sys.platform == "win32" and (appcontainer.default_folder() / "image" / appcontainer.DESCRIPTION).is_file()


class TheRightsOfAFolder(unittest.TestCase):
    """What is written on a folder above the sandbox, the root of a drive included: nothing may be lost there."""
    ROOT = "D:PAI(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)"
    INHERITING = "D:AI(A;;FA;;;BA)(A;OICIID;FA;;;SY)(A;OICIID;0x1200a9;;;BU)"

    def test_the_entry_is_added_and_everything_else_is_kept(self):
        after = appcontainer.changed(self.ROOT, SID, appcontainer.SEE_IT_IS_THERE)
        self.assertEqual(after, self.ROOT + f"(A;;0x100080;;;{SID})")

    def test_it_goes_after_what_the_folder_says_and_before_what_it_inherits(self):
        after = appcontainer.changed(self.INHERITING, SID, appcontainer.SEE_IT_IS_THERE)
        self.assertEqual(after, f"D:AI(A;;FA;;;BA)(A;;0x100080;;;{SID})(A;OICIID;FA;;;SY)(A;OICIID;0x1200a9;;;BU)")

    def test_an_older_entry_of_the_sandbox_is_replaced(self):
        before = self.ROOT + f"(A;;0x80;;;{SID})"
        self.assertEqual(appcontainer.changed(before, SID, appcontainer.SEE_IT_IS_THERE), self.ROOT + f"(A;;0x100080;;;{SID})")

    def test_rights_in_an_order_windows_does_not_write_are_left_alone(self):
        """An entry of the folder after one it inherits: putting the new one "between" would lose or repeat one."""
        for given in (appcontainer.SEE_IT_IS_THERE, None):
            self.assertIsNone(appcontainer.changed("D:AI(A;ID;FA;;;SY)(A;;FA;;;BA)", SID, given))

    def test_taking_it_back_gives_what_was_there(self):
        for rights in (self.ROOT, self.INHERITING):
            after = appcontainer.changed(rights, SID, appcontainer.SEE_IT_IS_THERE)
            self.assertEqual(appcontainer.changed(after, SID, None), rights)

    def test_given_twice_it_is_there_once(self):
        once = appcontainer.changed(self.ROOT, SID, appcontainer.SEE_IT_IS_THERE)
        self.assertEqual(appcontainer.changed(once, SID, appcontainer.SEE_IT_IS_THERE), once)

    def test_another_sandbox_is_not_touched(self):
        with_other = appcontainer.changed(self.ROOT, OTHER, appcontainer.WORK_IN_IT)
        self.assertEqual(appcontainer.changed(with_other, SID, None), with_other)
        self.assertIn(f"(A;OICI;0x1301bf;;;{OTHER})", appcontainer.changed(with_other, SID, appcontainer.SEE_IT_IS_THERE))

    def test_rights_written_another_way_are_left_alone(self):
        for rights in ("", "D:", "D:PAI", "O:BAD:(A;;FA;;;BA)", 'D:(XA;;FA;;;BA;(@User.Title=="PM"))', "D:(A;;FA;;;BA) (A;;FA;;;SY)",
                       "S:(ML;;NW;;;LW)"):
            self.assertIsNone(appcontainer.changed(rights, SID, appcontainer.SEE_IT_IS_THERE), rights)
        self.assertIsNone(appcontainer.changed("D:(A;;FA)", SID, None))


class WhatLooksLikeASecret(unittest.TestCase):
    def test_the_names_that_stop_the_trial(self):
        for name in ("OPENAI_API_KEY", "GH_TOKEN", "client_secret", "DB_PASSWORD", "PGPWD", "AZURE_CREDENTIALS"):
            self.assertTrue(appcontainer.LOOKS_SECRET.search(name), name)
        for name in ("Path", "TEMP", "OneDrive", "JAVA_HOME", "NUMBER_OF_PROCESSORS", "ComSpec"):
            self.assertFalse(appcontainer.LOOKS_SECRET.search(name), name)

    @unittest.skipUnless(BUILT, "Windows, and the sandbox built")
    def test_a_variable_named_like_a_secret_stops_the_trial_until_the_person_has_looked(self):
        with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["MY_API_KEY"]), \
                unittest.mock.patch.object(appcontainer, "looked_at", lambda folder: []):
            with self.assertRaises(appcontainer.SettingsError) as stopped:
                appcontainer.create({}).notices()
            self.assertIn("MY_API_KEY", str(stopped.exception))
            self.assertIn("python -m localbench.sandboxes.appcontainer checked", str(stopped.exception))
            self.assertEqual(appcontainer.create({"variables_checked": True}).notices(), [("sandbox_windows_sees", {})])
        with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: []):
            self.assertEqual(appcontainer.create({}).notices(), [("sandbox_windows_sees", {})])

    @unittest.skipUnless(BUILT, "Windows, and the sandbox built")
    def test_a_name_the_person_looked_at_does_not_stop_it_again_and_a_new_one_does(self):
        with unittest.mock.patch.object(appcontainer, "looked_at", lambda folder: ["MY_API_KEY"]):
            with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["My_Api_Key"]):
                self.assertEqual(appcontainer.create({}).notices(), [("sandbox_windows_sees", {})])
            with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["My_Api_Key", "NEW_TOKEN"]):
                with self.assertRaises(appcontainer.SettingsError) as stopped:
                    appcontainer.create({}).notices()
                self.assertIn("NEW_TOKEN", str(stopped.exception))
                self.assertNotIn("My_Api_Key", str(stopped.exception))

    def test_saying_they_hold_no_secret_keeps_their_names_and_never_what_they_hold(self):
        with tempfile.TemporaryDirectory() as made:
            folder, said = Path(made), []
            with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["My_Api_Key"]):
                self.assertEqual(appcontainer.checked(folder, said.append), 2)  # no sandbox there
                (folder / appcontainer.OURS).write_text("made by the build")
                self.assertEqual(appcontainer.checked(folder, said.append), 0)
            with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["OTHER_TOKEN"]):
                self.assertEqual(appcontainer.checked(folder, said.append), 0)
            self.assertEqual(appcontainer.looked_at(folder), ["MY_API_KEY", "OTHER_TOKEN"])
            (folder / appcontainer.LOOKED_AT).write_text("not a list")
            self.assertEqual(appcontainer.looked_at(folder), [])

    @unittest.skipUnless(sys.platform == "win32", "the registry of Windows")
    def test_only_names_are_read(self):
        self.assertTrue(all(isinstance(name, str) and appcontainer.LOOKS_SECRET.search(name) for name in appcontainer.secret_looking()))


class TheNameOfAFileGivenToTheSandbox(unittest.TestCase):
    def test_a_name_stays_in_the_work_folder(self):
        self.assertEqual(appcontainer.inside_the_folder("start/notes.txt").parts, ("start", "notes.txt"))
        self.assertEqual(appcontainer.inside_the_folder("start\\notes.txt").parts, ("start", "notes.txt"))

    def test_a_name_that_leaves_it_is_refused(self):
        for name in ("../outside.txt", "start/../../outside.txt", "/absolute.txt", "C:/Users/someone/file.txt", "C:file.txt",
                     "notes.txt:hidden", "", ".", "\\\\server\\share\\file.txt"):
            with self.assertRaises(OSError, msg=name):
                appcontainer.inside_the_folder(name)


class AProgramThatClosesWhatItPrints(unittest.TestCase):
    def test_it_is_still_stopped_at_the_time_limit(self):
        """The end of what it prints is not the end of the program: the bench waited for it without a limit."""
        program = subprocess.Popen([sys.executable, "-c", "import os, time\nprint('before', flush=True)\nos.close(1)\nos.close(2)\ntime.sleep(60)"],
                                   stdout=subprocess.PIPE)
        started = time.perf_counter()
        code, printed, _, _ = watch(program, None, 2)
        self.assertLess(time.perf_counter() - started, 20)
        self.assertEqual((code, printed.strip()), (None, b"before"))


class TheCommands(unittest.TestCase):
    def test_a_word_it_does_not_know_builds_nothing(self):
        for words in (["undo"], ["paths"], ["build", "undo"], ["--help-me"], ["path", "undo", "more"]):
            with self.assertRaises(SystemExit, msg=words), contextlib.redirect_stderr(io.StringIO()):
                appcontainer.main(words)

    @unittest.skipUnless(sys.platform == "win32", "the folders of Windows")
    def test_the_build_empties_no_folder_it_did_not_make(self):
        with tempfile.TemporaryDirectory() as made:
            folder, said = Path(made), []
            self.assertTrue(appcontainer.ours(folder, said.append))  # empty: it may settle there
            (folder / "image").mkdir()
            (folder / "image" / "holiday.jpg").write_bytes(b"a photo")
            self.assertFalse(appcontainer.ours(folder, said.append))
            self.assertEqual(appcontainer.build(folder, said.append), 2)
            self.assertEqual((folder / "image" / "holiday.jpg").read_bytes(), b"a photo")
            (folder / appcontainer.OURS).write_text("made by the build")
            self.assertTrue(appcontainer.ours(folder, said.append))

    @unittest.skipUnless(sys.platform == "win32", "the adapter refuses the other systems before it reads its settings")
    def test_an_image_that_did_not_pass_its_checks_is_refused(self):
        with tempfile.TemporaryDirectory() as made:
            (Path(made) / "image").mkdir()
            (Path(made) / "image" / appcontainer.DESCRIPTION).write_text('{"python": "3.12"}')
            with self.assertRaises(appcontainer.SettingsError) as refused:
                appcontainer.create({"folder": made})
            self.assertIn("did not pass its own checks", str(refused.exception))

    @unittest.skipUnless(BUILT, "Windows, and the sandbox built")
    def test_a_limit_that_would_be_no_limit_is_refused(self):
        for settings in ({"memory": "0"}, {"memory": "-1g"}, {"memory": "inf"}, {"memory": "nan"}, {"memory": "much"}, {"memory": "1m"},
                         {"processes": 0}, {"processes": -3}, {"processes": True}, {"processes": "many"}, {"processes": 2.5}):
            with self.assertRaises(appcontainer.SettingsError, msg=settings):
                appcontainer.create(settings)


@unittest.skipUnless(sys.platform != "win32", "the refusal is for the other systems")
class ElsewhereThanWindows(unittest.TestCase):
    def test_the_adapter_says_what_to_use_instead(self):
        with self.assertRaises(appcontainer.SettingsError) as refused:
            appcontainer.create({})
        self.assertIn("docker", str(refused.exception))


class StoppingAProgram(unittest.TestCase):
    """What replaces the taskkill of Windows in the sandbox (localbench/sandboxes/taskkill.py)."""

    def test_what_opencode_asks_is_understood(self):
        self.assertEqual(taskkill.understood(["/pid", "5104", "/T", "/F"]), ([5104], [], True))
        self.assertEqual(taskkill.understood(["-F", "-IM", "Node.exe"]), ([], ["node.exe"], False))
        for words in ([], ["/F"], ["/pid"], ["/pid", "x"], ["/pid", "1", "/S", "server"]):
            self.assertIsNone(taskkill.understood(words), words)

    def test_the_family_of_a_program(self):
        programs = {10: (1, "a"), 11: (10, "b"), 12: (11, "c"), 13: (10, "older"), 20: (1, "other"), 0: (0, "idle")}
        ages = {10: 100, 11: 110, 12: 120, 13: 50}  # 13 had for parent an earlier program of the same number
        self.assertEqual(taskkill.with_what_it_started(10, programs, ages.get), [10, 11, 12])
        self.assertEqual(taskkill.with_what_it_started(0, programs), [0])  # its own parent: no endless loop

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_a_program_is_stopped_with_what_it_started_and_no_other(self):
        waits = [sys.executable, "-c", "import time; time.sleep(60)"]
        starts = [sys.executable, "-c", "import subprocess, sys, time\n"
                  "print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']).pid, flush=True)\ntime.sleep(60)"]
        other, parent = subprocess.Popen(waits), subprocess.Popen(starts, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (other.kill(), other.wait(), parent.kill(), parent.wait(), parent.stdout.close()))
        child = int(parent.stdout.readline())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(taskkill.main(["/pid", str(parent.pid), "/T", "/F"]), 0)
        self.assertIn(f"PID {child} ", out.getvalue())
        self.assertIsNotNone(parent.wait(10))
        self.assertIsNone(other.poll())
        with contextlib.redirect_stdout(out):
            self.assertEqual(taskkill.main(["/F", "/IM", "no-program-has-this-name.exe"]), 128)


@unittest.skipUnless(BUILT, "Windows, and the sandbox built: python -m localbench.sandboxes.appcontainer")
class ARealWindowsSandbox(ServerTest):
    PROBE = ("import os, socket, sys, urllib.request\n"
             "direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))\n"
             "print('model:', direct.open(sys.argv[1] + '/v1/models', timeout=20).read().decode())\n"
             "for name, action in (('internet', lambda: socket.create_connection(('1.1.1.1', 443), timeout=5)),\n"
             "                     ('name', lambda: socket.getaddrinfo('example.org', 443)),\n"
             "                     ('server of the computer', lambda: socket.create_connection(('127.0.0.1', int(sys.argv[2])), timeout=5)),\n"
             "                     ('home', lambda: os.listdir(sys.argv[3])),\n"
             "                     ('write at home', lambda: open(sys.argv[3] + '/local-ai-bench-test.txt', 'w')),\n"
             "                     ('beside the box', lambda: open(sys.argv[4] + '/written.txt', 'w')),\n"
             "                     ('image', lambda: open(sys.argv[5] + '/written.txt', 'w'))):\n"
             "    try:\n        action()\n        print(name, 'REACHED')\n"
             "    except OSError as error:\n        print(name, 'refused')\n"
             "print('secret:', os.environ.get('SOMETHING_OF_THE_PERSON'), '| home:', os.environ['USERPROFILE'])\n"
             "open('made-inside.txt', 'w').write('hello')\n")

    def opened(self, **settings):
        box = appcontainer.create(settings).open()
        self.addCleanup(box.close)
        return box

    def test_what_a_program_inside_can_reach(self):
        with unittest.mock.patch.dict("os.environ", {"SOMETHING_OF_THE_PERSON": "not for the sandbox"}):
            box = self.opened()
            box.put({"probe.py": self.PROBE.encode(), "start/notes.txt": b"to read"})
            address = box.door(openai.create({"url": self.url, "key_env": ""}).forward)
            port = self.url.rsplit(":", 1)[1].strip("/")  # the fake model: a server of this computer, outside the sandbox
            code, printed = box.run(["python3", "probe.py", address, port, str(Path.home()), str(box.sandbox.boxes), str(box.sandbox.image)], 90)
        self.addCleanup((Path.home() / "local-ai-bench-test.txt").unlink, missing_ok=True)
        self.assertEqual(code, 0, printed)
        self.assertIn('model: {"data": [{"id": "fake-model"}]}', printed)  # through the door, and only through it
        self.assertEqual([line for line in printed.splitlines() if "REACHED" in line], [])
        self.assertEqual(printed.count("refused"), 7, printed)
        self.assertIn(f"secret: None | home: {box.home}", printed)
        self.assertEqual(box.asked(), [("GET", "/v1/models")])
        left = box.files()
        self.assertEqual((left["made-inside.txt"], left["start/notes.txt"]), (b"hello", b"to read"))

    def test_a_command_is_stopped_at_its_time_limit_with_what_it_started(self):
        box = self.opened()
        box.put({"long.py": b"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                            b"print('started', flush=True)\ntime.sleep(120)\n",
                 "leaves.py": b"import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\nprint('left one')\n"})
        started = time.perf_counter()
        code, printed = box.run(["python3", "long.py"], 3)
        self.assertIsNone(code)
        self.assertIn("started", printed)
        code, printed = box.run(["python3", "leaves.py"], 60)  # what a command leaves running does not hold the bench
        self.assertEqual((code, printed.strip()), (0, "left one"))
        self.assertLess(time.perf_counter() - started, 30)

    def test_a_command_is_stopped_from_inside_the_way_opencode_does_it(self):
        """The taskkill of Windows waits for ever here: WMI is refused to it."""
        box = self.opened()
        box.put({"stops.py": b"import os, subprocess, sys\n"
                             b"long = subprocess.Popen([os.environ['ComSpec'], '/d', '/c', sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                             b"asked = subprocess.run([os.environ['ComSpec'], '/d', '/s', '/c', f'taskkill /pid {long.pid} /T /F'], capture_output=True, text=True, timeout=20)\n"
                             b"print(asked.returncode, asked.stdout.count('SUCCESS'), long.wait(10))\n"})
        code, printed = box.run(["python3", "stops.py"], 60)
        self.assertEqual((code, printed.split()), (0, ["0", "2", "1"]), printed)
        self.assertNotIn(".tools/taskkill.py", box.files())  # it stands in the home folder, not among the files of the task

    def test_a_command_the_bench_gives_up_on_is_stopped_before_its_time(self):
        box, started = self.opened(), time.perf_counter()
        code, printed = box.run(["python3", "-c", "import time\nprint('started', flush=True)\ntime.sleep(60)"], 60,
                                given_up=lambda: time.perf_counter() - started > 2)
        self.assertEqual((code, printed.strip()), (None, "started"))
        self.assertLess(time.perf_counter() - started, 20)

    def test_what_is_printed_without_end_is_cut(self):
        box = self.opened()
        with unittest.mock.patch("localbench.sandboxes.appcontainer.MOST_PRINTED", 2 ** 20):
            code, printed = box.run(["python3", "-c", "import sys\nwhile True:\n    sys.stdout.write('x' * 65536)"], 60)
        self.assertIsNone(code)
        self.assertTrue(printed.endswith(appcontainer.CUT))
        self.assertLess(len(printed), 2 ** 20 + 200)

    def test_the_memory_of_a_task_is_limited(self):
        box = self.opened(memory="256m")
        code, printed = box.run(["python3", "-c", "kept = bytearray(700 * 2 ** 20)\nprint('got', len(kept))"], 60)
        self.assertNotIn("got", printed)
        self.assertNotEqual(code, 0, printed)
        code, printed = box.run(["python3", "-c", "kept = bytearray(100 * 2 ** 20)\nprint('got', len(kept))"], 60)
        self.assertEqual((code, printed.strip()), (0, f"got {100 * 2 ** 20}"))

    def test_a_link_left_by_a_task_is_not_followed(self):
        """The bench can read the files of the person: a task must not make it bring them back. Windows refuses
        today that a program of the sandbox makes such a link (seen on Windows 11); the bench does not count on it,
        so the link is made here, from outside."""
        import _winapi
        box = self.opened()
        box.put({"kept.txt": b"kept", "deeper/kept.txt": b"kept too"})
        _winapi.CreateJunction(str(Path.home()), str(box.work / "to-the-person"))
        _winapi.CreateJunction(str(Path.home()), str(box.work / "deeper" / "to-the-person"))
        self.assertTrue(any((box.work / "to-the-person").iterdir()))  # the link works: following it would bring files back
        self.assertEqual(sorted(box.files()), ["deeper/kept.txt", "kept.txt"])

    def test_the_work_folder_turned_into_a_link_is_refused(self):
        import _winapi
        box = self.opened()
        code, printed = box.run(["python3", "-c", "import os\nos.chdir('..')\nos.rename('work', 'was-work')\nprint('moved')"], 60)
        self.assertEqual((code, printed.strip()), (0, "moved"))  # a task can do this much by itself
        _winapi.CreateJunction(str(Path.home()), str(box.work))
        with self.assertRaises(OSError):
            box.files()

    def test_a_closed_box_leaves_nothing(self):
        box = appcontainer.create({}).open()
        box.put({"made.txt": b"x"})
        box.door(lambda *asked: (200, {}, b""))
        box.run(["python3", "-c", "import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])"], 60)
        started = time.perf_counter()
        box.close()
        self.assertLess(time.perf_counter() - started, 20)
        self.assertFalse(box.folder.exists())
        self.assertEqual(list(box.sandbox.boxes.iterdir()), [])
        box.close()  # twice does no harm

    def test_commands_one_after_the_other_do_not_stop_each_other(self):
        """What a command left is stopped when it ends: that must be over before the next one starts."""
        box = self.opened()
        for turn in range(25):
            code, printed = box.run(["python3", "-I", "-c", f"print({turn})"], 60)
            self.assertEqual((code, printed.strip()), (0, str(turn)))

    def test_a_program_that_closes_what_it_prints_is_stopped_at_the_time_limit(self):
        box = self.opened()
        started = time.perf_counter()
        code, _ = box.run(["python3", "-c", "import os, time\nos.close(1)\nos.close(2)\ntime.sleep(120)"], 3)
        self.assertIsNone(code)
        self.assertLess(time.perf_counter() - started, 30)

    def test_the_number_of_programs_of_a_task_is_limited(self):
        box = self.opened(processes=5)
        code, printed = box.run(["python3", "-c", "import subprocess, sys\nmade = 0\ntry:\n    for _ in range(20):\n"
                                                  "        subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                                                  "        made += 1\nexcept OSError:\n    pass\nprint(made)"], 60)
        self.assertEqual(code, 0, printed)
        self.assertLessEqual(int(printed), 4)

    def test_one_box_at_a_time(self):
        """Every box runs as the same AppContainer: a second one, open at the same time, could write in the first."""
        box = self.opened()
        with unittest.mock.patch.object(appcontainer, "WAIT_FOR_ANOTHER", 0):
            with self.assertRaises(appcontainer.SettingsError) as refused:
                appcontainer.create({}).open()
        self.assertIn("one at a time", str(refused.exception))
        self.assertEqual([place.name for place in box.sandbox.boxes.iterdir()], [box.folder.name])  # the refusal removed nothing
        self.assertEqual(box.run(["python3", "-c", "import tempfile\nprint(len(tempfile.mkdtemp()) > 0)"], 60)[0], 0)  # nor what Windows keeps

    def test_what_an_interrupted_run_left_is_removed_before_the_next_task(self):
        left = appcontainer.default_folder() / "boxes" / "left-by-a-run"
        (left / "work").mkdir(parents=True)
        (left / "work" / "old.txt").write_text("old")
        self.opened()
        self.assertFalse(left.exists())

    def test_a_box_that_cannot_be_made_clean_is_not_opened(self):
        with unittest.mock.patch.object(appcontainer, "emptied", unittest.mock.Mock(side_effect=OSError("Windows kept it"))):
            with self.assertRaises(appcontainer.SettingsError) as refused:
                appcontainer.create({}).open()
        self.assertIn("Windows kept it", str(refused.exception))
        self.assertEqual(self.opened().run(["python3", "-c", "print('next')"], 60)[0], 0)  # and nothing is held after the refusal

    def test_names_windows_does_not_take_as_they_are(self):
        """A program of the sandbox can make them: longer than 260 characters, kept by Windows (aux), ending with a dot."""
        box = self.opened()
        top, deep = appcontainer.as_it_is(box.work), "\\".join(["d" * 100, "e" * 100, "f" * 100])
        os.makedirs(top + "\\" + deep)
        for name in ("aux.txt", "notes.", deep + "\\deep.txt"):
            with open(top + "\\" + name, "wb") as file:
                file.write(b"kept")
        self.assertEqual(box.files(), {"aux.txt": b"kept", "notes.": b"kept", deep.replace("\\", "/") + "/deep.txt": b"kept"})
        box.close()
        self.assertFalse(box.folder.exists())

    def test_a_folder_closed_to_everybody_is_removed_all_the_same(self):
        box = self.opened()
        box.put({"closed/inside.txt": b"x", "closed-file.txt": b"x"})
        for name in ("closed", "closed-file.txt"):
            appcontainer.write_rights(box.work / name, "D:P")  # nobody may enter: what a program can ask for when it makes one
        with self.assertRaises(OSError):
            os.listdir(box.work / "closed")
        box.close()
        self.assertFalse(box.folder.exists())

    def test_a_file_is_not_put_through_a_link(self):
        import _winapi
        with tempfile.TemporaryDirectory() as elsewhere:
            box = self.opened()
            _winapi.CreateJunction(elsewhere, str(box.work / "start"))
            with self.assertRaises(OSError):
                box.put({"start/notes.txt": b"for the task"})
            self.assertEqual(os.listdir(elsewhere), [])

    def test_a_try_that_breaks_down_has_shown_nothing(self):
        box = self.opened()
        with unittest.mock.patch.dict(appcontainer.PROBES, {"break down": "raise ValueError('broke')", "do it": "pass", "be refused": "raise OSError()"},
                                      clear=True):
            self.assertEqual(appcontainer.probed(box), {"break down": False, "do it": False, "be refused": True})

    def test_a_sandbox_that_does_not_hold_any_more_stops_the_trial(self):
        with unittest.mock.patch.object(appcontainer, "probed", lambda box: {"reach the internet": False, "change the image": True}):
            with self.assertRaises(appcontainer.SettingsError) as stopped:
                appcontainer.create({"variables_checked": True}).notices()
        self.assertIn("could reach the internet", str(stopped.exception))
        self.assertEqual(list((appcontainer.default_folder() / "boxes").iterdir()), [])

    def test_the_door_takes_no_question_of_any_length(self):
        box = self.opened()
        address = box.door(lambda *asked: (200, "text/plain", [b"answered"]))
        ask = ("import http.client, sys\nfrom urllib.parse import urlparse\nplace = urlparse(sys.argv[1])\n"
               "for length in ('5', str(2 ** 40), '-1', 'much'):\n"
               "    asking = http.client.HTTPConnection(place.hostname, place.port, timeout=20)\n"
               "    asking.putrequest('POST', '/v1/x')\n    asking.putheader('Content-Length', length)\n    asking.endheaders()\n"
               "    asking.send(b'hello')\n    print(asking.getresponse().status)\n    asking.close()")
        code, printed = box.run(["python3", "-I", "-c", ask, address], 60)
        self.assertEqual((code, printed.split()), (0, ["200", "413", "413", "413"]), printed)

    def test_a_task_finds_nothing_a_task_before_it_left_outside_its_folder(self):
        """Windows keeps a folder and a corner of the registry for the sandbox, which its programs can write."""
        kept = Path(os.environ["LOCALAPPDATA"]) / "Packages" / appcontainer.PROFILE / "AC"
        storage = "/".join(["Software", "Classes", "Local Settings", "Software", "Microsoft", "Windows", "CurrentVersion", "AppContainer",
                            "Storage", appcontainer.PROFILE]).replace("/", "\\")
        leave = ("import sys, winreg\nopen(sys.argv[1] + '/left.txt', 'w').write('for the next task')\n"
                 "winreg.SetValueEx(winreg.CreateKey(winreg.HKEY_CURRENT_USER, sys.argv[2] + '\\\\left'), 'note', 0, winreg.REG_SZ, 'for the next task')\nprint('left')")
        find = ("import os, sys, winreg\nprint('file:', os.path.exists(sys.argv[1] + '/left.txt'))\n"
                "try:\n    winreg.OpenKey(winreg.HKEY_CURRENT_USER, sys.argv[2] + '\\\\left')\n    print('key: True')\nexcept OSError:\n    print('key: False')")
        first = appcontainer.create({}).open()
        try:
            code, printed = first.run(["python3", "-c", leave, str(kept), storage], 60)
            self.assertEqual((code, printed.strip()), (0, "left"))  # it can: that is why both are thrown away
        finally:
            first.close()
        self.assertFalse((kept / "left.txt").exists())
        code, printed = self.opened().run(["python3", "-c", find, str(kept), storage], 60)
        self.assertEqual((code, printed.split()), (0, ["file:", "False", "key:", "False"]))

    def test_the_temporary_files_of_a_program_stay_out_of_the_work_folder(self):
        """Windows gives the programs of an AppContainer a temporary folder of its own choosing: it must exist in the
        box, or their temporary files land next to the files of the task."""
        box = self.opened()
        code, printed = box.run(["python3", "-c", "import tempfile\nwith tempfile.NamedTemporaryFile(delete=False) as file:\n"
                                                  "    file.write(b'x')\nprint(file.name)"], 60)
        self.assertEqual(code, 0, printed)
        made = Path(printed.strip())
        self.assertTrue(made.is_file())
        self.assertTrue(made.is_relative_to(box.home), made)
        self.assertEqual(box.files(), {})

    def test_a_page_is_tried_in_the_browser_of_the_sandbox(self):
        """The same scenario as in the container (tests/test_sandbox.py): a check must behave the same in both."""
        from localbench.tasks import tools
        box = self.opened()
        if not tools.browser(box):
            self.skipTest("this sandbox was built without a browser")
        box.put({"index.html": b"<html><head><title>start</title></head><body><script>document.title = 'ready'</script></body></html>"})
        played = tools.play_in_browser(box, {"page": "index.html", "prelude": "const title = () => document.title;", "steps": [
            {"name": "the script of the page ran", "do": "return title() === 'ready';"},
            {"name": "a dialog does not block", "do": "alert('nobody is there'); return true;"},
            {"name": "something is stored", "do": "localStorage.setItem('kept', 'yes'); return true;"},
            {"reopen": True},
            {"name": "it is still there after the page was closed", "do": "return localStorage.getItem('kept') === 'yes';"},
            {"name": "a wrong expectation", "do": "return title() === 'something else';"},
            {"name": "an error of the page", "do": "return nothing.here;"},
            {"name": "no internet from the page", "do": "try { await fetch('https://example.org'); return false; } catch (error) { return true; }"}]})
        error = played.pop("an error of the page")
        self.assertIn("ReferenceError: nothing is not defined", error)
        self.assertEqual(played, {"the script of the page ran": True, "a dialog does not block": True, "something is stored": True,
                                  "it is still there after the page was closed": True, "a wrong expectation": False,
                                  "no internet from the page": True})

    def test_what_the_result_says_of_the_sandbox_names_nothing_of_the_computer(self):
        described = str(appcontainer.create({}).describe())
        self.assertIn("windows-appcontainer", described)
        for private in (os.environ.get("USERNAME", "\0"), str(Path.home()), os.environ.get("COMPUTERNAME", "\0")):
            self.assertNotIn(private, described)


if __name__ == "__main__":
    unittest.main()
