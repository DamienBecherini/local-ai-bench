"""Tests of the Windows sandbox (localbench/sandboxes/appcontainer.py).

The first classes call no Windows function and run everywhere. The last one starts real programs in the
sandbox: it needs Windows and the sandbox built (python -m localbench.sandboxes.appcontainer), and is skipped
otherwise. It does not need the administrator step ("path"): only OpenCode does.
"""
import os
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

from localbench.candidates import openai
from localbench.sandboxes import appcontainer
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
        self.assertEqual(after, self.ROOT + f"(A;;0x80;;;{SID})")

    def test_it_goes_after_what_the_folder_says_and_before_what_it_inherits(self):
        after = appcontainer.changed(self.INHERITING, SID, appcontainer.SEE_IT_IS_THERE)
        self.assertEqual(after, f"D:AI(A;;FA;;;BA)(A;;0x80;;;{SID})(A;OICIID;FA;;;SY)(A;OICIID;0x1200a9;;;BU)")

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


class WhatLooksLikeASecret(unittest.TestCase):
    def test_the_names_that_stop_the_trial(self):
        for name in ("OPENAI_API_KEY", "GH_TOKEN", "client_secret", "DB_PASSWORD", "PGPWD", "AZURE_CREDENTIALS"):
            self.assertTrue(appcontainer.LOOKS_SECRET.search(name), name)
        for name in ("Path", "TEMP", "OneDrive", "JAVA_HOME", "NUMBER_OF_PROCESSORS", "ComSpec"):
            self.assertFalse(appcontainer.LOOKS_SECRET.search(name), name)

    @unittest.skipUnless(BUILT, "Windows, and the sandbox built")
    def test_a_variable_named_like_a_secret_stops_the_trial_until_the_person_has_looked(self):
        with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: ["MY_API_KEY"]):
            with self.assertRaises(appcontainer.SettingsError) as stopped:
                appcontainer.create({}).notices()
            self.assertIn("MY_API_KEY", str(stopped.exception))
            self.assertIn("variables_checked = true", str(stopped.exception))
            self.assertEqual(appcontainer.create({"variables_checked": True}).notices(), [("sandbox_windows_sees", {})])
        with unittest.mock.patch.object(appcontainer, "secret_looking", lambda: []):
            self.assertEqual(appcontainer.create({}).notices(), [("sandbox_windows_sees", {})])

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


@unittest.skipUnless(sys.platform != "win32", "the refusal is for the other systems")
class ElsewhereThanWindows(unittest.TestCase):
    def test_the_adapter_says_what_to_use_instead(self):
        with self.assertRaises(appcontainer.SettingsError) as refused:
            appcontainer.create({})
        self.assertIn("docker", str(refused.exception))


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
