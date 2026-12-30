"""Tests of the sandbox and of its door.

The door is tested without any container: the small server that normally runs inside the sandbox is
started here as an ordinary program, with the same two pipes. The test with a real container runs only
when it is asked for, because it needs a container tool and an image:

    BENCH_TEST_SANDBOX="docker|python:3.14-slim" python -m unittest tests.test_sandbox
    (the words of the container tool, separated by spaces, then the image)
"""
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

from localbench.candidates import openai
from localbench import door as door_module
from localbench.door import Door
from localbench.sandboxes import docker
from localbench.tasks import tools
from tests.fake import FakeServer, ServerTest

DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
REAL = os.environ.get("BENCH_TEST_SANDBOX", "")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class TheDoor(ServerTest):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        process = subprocess.Popen([sys.executable, str(docker.INSIDE), str(self.port)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, bufsize=0)
        environment = unittest.mock.patch.dict("os.environ", {"BENCH_API_KEY": "kept-outside"})
        environment.start()
        self.addCleanup(environment.stop)
        self.door = Door(process, openai.create({"url": self.url, "key_env": "BENCH_API_KEY"}).forward)
        self.addCleanup(self.door.close)

    def ask(self, path: str, body: dict | None = None) -> tuple[int, str]:
        data = json.dumps(body).encode() if body is not None else None
        try:
            with DIRECT.open(urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data,
                                                    {"Content-Type": "application/json"}), timeout=20) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_a_request_from_inside_reaches_the_model_with_the_key_added_outside(self):
        self.assertEqual(self.ask("/v1/models"), (200, '{"data": [{"id": "fake-model"}]}'))
        self.assertEqual(FakeServer.listed, ["Bearer kept-outside"])

    def test_an_answer_comes_back_piece_by_piece(self):
        question = {"model": "fake-model", "max_tokens": 5, "messages": [{"role": "user", "content": "hello"}]}
        status, text = self.ask("/v1/chat/completions", question)
        self.assertEqual(status, 200)
        self.assertEqual(text.count("data: "), 7)  # five words, the token counts, the end
        self.assertEqual(FakeServer.seen[0], (question, "Bearer kept-outside"))

    def test_a_long_question_goes_through_whole(self):
        question = {"model": "fake-model", "max_tokens": 2, "messages": [{"role": "user", "content": "long " * 200_000}]}
        status, _ = self.ask("/v1/chat/completions", question)  # a megabyte: a pipe gives it in many pieces
        self.assertEqual((status, FakeServer.seen[0][0]), (200, question))

    def test_the_door_leads_to_the_api_of_the_model_only(self):
        status, text = self.ask("/somewhere/else")
        self.assertEqual((status, FakeServer.listed), (403, []))
        self.assertIn("only GET /v1/models and POST /v1/chat/completions go through the door", text)
        self.assertEqual(self.door.asked, [("GET", "/somewhere/else")])  # and what was asked is kept

    def test_nothing_but_a_chat_question_and_the_list_of_models_goes_through(self):
        """Seen in the review: files, adapters, paths that climb out of /v1/, another method."""
        for path, body in (("/v1/files/abc/content", None), ("/v1/../slots?action=erase", None), ("/v1/%2e%2e/admin", None),
                           ("/v1/models?x=1", None), ("/v1/unload_lora_adapter", {}), ("/v1/models", {}), ("/v1/chat/completions/", {})):
            self.assertEqual(self.ask(path, body)[0], 403, path)
        self.assertEqual((FakeServer.listed, FakeServer.seen), ([], []))

    def test_a_question_is_rewritten_before_it_reaches_the_model(self):
        """The model of the candidate and no other, no address to fetch, and JSON only."""
        asked = {"model": "an-expensive-one", "max_tokens": 2, "messages": [{"role": "user", "content": "hello"}]}
        self.assertEqual(self.ask("/v1/chat/completions", asked)[0], 200)
        self.assertEqual(FakeServer.seen[0][0]["model"], "fake-model")
        picture = lambda address: {"max_tokens": 2, "messages": [{"role": "user", "content": [  # noqa: E731
            {"type": "text", "text": "hello"}, {"type": "image_url", "image_url": {"url": address}}]}]}
        for address in ("http://192.168.1.1/action?x=1", "https://example.org/a.png", "file:///etc/passwd", 7):
            status, text = self.ask("/v1/chat/completions", picture(address))
            self.assertEqual((status, "not by a link" in text), (400, True), address)
        self.assertEqual(self.ask("/v1/chat/completions", picture("data:image/png;base64,AAAA"))[0], 200)
        self.assertEqual(len(FakeServer.seen), 2)
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", b"not json", {"Content-Type": "text/plain"})
        with self.assertRaises(urllib.error.HTTPError) as refused:
            DIRECT.open(request, timeout=20)
        self.assertEqual(refused.exception.code, 400)

    def test_no_more_than_a_few_requests_are_served_at_once(self):
        for _ in range(door_module.MOST_AT_ONCE):
            self.assertTrue(self.door.free.acquire(blocking=False))
        self.assertEqual(self.ask("/v1/models")[0], 429)
        self.door.free.release()
        self.assertEqual(self.ask("/v1/models")[0], 200)

    def test_an_error_of_the_model_is_given_back_as_it_is(self):
        FakeServer.limit = 3
        status, text = self.ask("/v1/chat/completions", {"model": "m", "max_tokens": 5, "messages": [{"role": "user", "content": "too long"}]})
        self.assertEqual(status, 400)
        self.assertIn("exceeds the available context size", text)


class APipeThatGivesLittle(unittest.TestCase):
    """A pipe may give a message in pieces of any size (seen with a real container: a question of an agent
    tool arrived cut). The door waits for the whole message."""

    class Pieces:
        def __init__(self, data: bytes):
            self.data = data

        def read(self, size: int) -> bytes:
            piece, self.data = self.data[:min(size, 3)], self.data[min(size, 3):]
            return piece

    def test_a_message_is_read_whole_whatever_the_pieces(self):
        frame = lambda kind, number, payload: door_module.HEADER.pack(kind, number, len(payload)) + payload  # noqa: E731
        asked = json.dumps({"method": "POST", "path": "/v1/chat/completions", "type": "application/json"}).encode()
        body = b"a question longer than one piece of the pipe"
        incoming = frame(door_module.HEAD, 0, b"ready") + frame(door_module.REQUEST, 1, struct.pack(">I", len(asked)) + asked + body)
        received, answered = [], threading.Event()

        def answer(method, path, kind, content):
            received.append((method, path, content))
            answered.set()
            return 200, "application/json", iter([b"{}"])

        Door(unittest.mock.Mock(stdout=self.Pieces(incoming)), answer)
        self.assertTrue(answered.wait(5))
        self.assertEqual(received, [("POST", "/v1/chat/completions", body)])

    def test_a_message_longer_than_any_honest_one_shuts_the_door(self):
        """A program of the sandbox can write to the pipe itself: a size of 4 GB must not be believed."""
        ready = door_module.HEADER.pack(door_module.HEAD, 0, 5) + b"ready"
        giant = door_module.HEADER.pack(door_module.REQUEST, 1, door_module.MOST_BYTES + 1) + b"x" * 100
        door = Door(unittest.mock.Mock(stdout=self.Pieces(ready + giant)), lambda *_: self.fail("nothing must be asked"))
        self.assertIsNone(door.read())

    def test_a_message_that_makes_no_sense_is_refused_and_the_door_goes_on(self):
        frame = lambda kind, number, payload: door_module.HEADER.pack(kind, number, len(payload)) + payload  # noqa: E731
        sent = []
        door = Door(unittest.mock.Mock(stdout=self.Pieces(frame(door_module.HEAD, 0, b"ready"))), lambda *_: (200, "text/plain", iter([b"ok"])))
        door.send = lambda kind, number, payload=b"": sent.append((kind, number, payload))
        for payload in (b"", b"\x00\x00\x00\x05nojso", struct.pack(">I", 2) + b"[]", struct.pack(">I", 2) + b"{}"):
            door.serve(7, payload)
        self.assertEqual([kind for kind, _, _ in sent], [door_module.HEAD, door_module.DATA, door_module.END] * 4)
        self.assertTrue(all(b'"status": 502' in payload for kind, _, payload in sent if kind == door_module.HEAD))

    def test_closing_stops_a_frozen_server_before_it_touches_the_pipes(self):
        """On Windows, closing a pipe waits for the reading going on in the other thread: the command is stopped first."""
        order = []
        pipe = lambda name: unittest.mock.Mock(close=lambda: order.append("close " + name))  # noqa: E731
        process = unittest.mock.Mock(stdin=pipe("in"), kill=lambda: order.append("kill"), wait=lambda: order.append("wait"))
        process.stdout = self.Pieces(door_module.HEADER.pack(door_module.HEAD, 0, 5) + b"ready")
        process.stdout.close = lambda: order.append("close out")
        Door(process, lambda *_: None).close()
        self.assertEqual(order, ["kill", "close in", "close out", "wait"])


class GivingUpOnAProgram(unittest.TestCase):
    def test_it_is_stopped_before_its_time_when_asked(self):
        """What the detection of a frozen agent tool (localbench/silence.py) uses, whatever the sandbox."""
        waits, started = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"], time.perf_counter()
        code, printed, _, _ = docker.bounded(waits, seconds=60, given_up=lambda: time.perf_counter() - started > 1.5)
        self.assertEqual((code, printed.strip()), (None, b"started"))
        self.assertLess(time.perf_counter() - started, 20)
        code, printed, _, _ = docker.bounded([sys.executable, "-c", "print('done')"], seconds=60, given_up=lambda: False)
        self.assertEqual((code, printed.strip()), (0, b"done"))


class Files(unittest.TestCase):
    def test_files_go_in_and_come_out_as_archives_read_in_memory(self):
        files = {"notes.txt": "début\n".encode(), "folder/table.csv": b"a;b\n1;2\n"}
        self.assertEqual(docker.unpack(docker.archive(files)), files)

    def test_only_regular_files_come_out(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as tar:
            link = tarfile.TarInfo("link-to-the-outside")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(link)
            real = tarfile.TarInfo("./real.txt")
            real.size = 2
            tar.addfile(real, io.BytesIO(b"ok"))
        self.assertEqual(docker.unpack(data.getvalue()), {"real.txt": b"ok"})


class TheContainerCommand(unittest.TestCase):
    def started_with(self, command):
        with unittest.mock.patch("localbench.sandboxes.docker.bounded", return_value=(0, b"", b"", False)) as asked:
            docker.create({"command": command, "image": "my-image"}).open()
        return asked.call_args.args[0]

    def test_what_the_container_is_started_with(self):
        words = self.started_with(["podman"])
        self.assertEqual(words[:2], ["podman", "run"])
        for expected in (["--pull", "never"], ["--network", "none"], ["--cap-drop", "ALL"], ["--security-opt", "no-new-privileges"],
                         ["--user", "1000:1000"], ["--read-only"],  # an image is never downloaded by the bench
                         ["--log-driver", "none"],  # what is printed inside is not kept on the disk of the computer
                         ["--memory", "4g"], ["--memory-swap", "4g"],  # no swap on top of the memory
                         ["--env", "HTTP_PROXY="], ["--env", "https_proxy="]):  # the proxy of the person stays outside
            self.assertIn(expected, [words[index:index + len(expected)] for index in range(len(words))])
        self.assertNotIn("-v", words)  # nothing of the computer is shared
        self.assertNotIn("--volume", words)
        mounts = [words[index + 1] for index, word in enumerate(words) if word == "--mount"]
        self.assertEqual([mount.split(",")[0] for mount in mounts], ["type=tmpfs"] * 3)  # folders in memory, nothing else
        self.assertEqual(words[-3], "my-image")

    def test_each_container_tool_is_asked_for_its_folders_in_its_own_words(self):
        """Podman refuses the words of Docker (seen with Podman 4.9: unknown mount option "uid=1000")."""
        for command in (["docker"], ["wsl", "-e", "docker"], ["C:/Program Files/Docker/docker.exe"], ["some-other-tool"]):
            words = self.started_with(command)
            self.assertIn("/work:exec,size=512m,uid=1000,gid=1000,mode=700", words, command)
            self.assertNotIn("--mount", words)
        for command in (["podman"], ["wsl", "-d", "Ubuntu", "-e", "podman"]):
            self.assertIn("type=tmpfs,destination=/work,tmpfs-size=512m,tmpfs-mode=700,U=true", self.started_with(command), command)

    def test_the_result_names_the_tool_and_never_what_the_person_typed(self):
        """A command or an image can name a computer or a person: the report promises it holds neither."""
        described = docker.create({"command": ["docker", "-H", "ssh://jeanne@nas-maison"], "image": "registry.home.example/jeanne/bench"}).describe()
        self.assertEqual((described["tool"], described["image"]), ("docker", "other"))
        self.assertEqual(docker.create({"command": ["nerdctl", "--context", "nas-de-jeanne"]}).describe()["tool"], "other")
        self.assertEqual(docker.create({"command": ["wsl", "-e", "podman"]}).describe()["image"], "local-ai-bench-office")

    def test_a_container_that_may_have_started_is_removed_when_the_start_is_interrupted(self):
        calls = []

        def interrupted(command, *_, **__):
            calls.append(command[1])
            if command[1] == "run":
                raise KeyboardInterrupt
            return 0, b"", b"", False

        with unittest.mock.patch("localbench.sandboxes.docker.bounded", side_effect=interrupted), self.assertRaises(KeyboardInterrupt):
            docker.create({}).open()
        self.assertEqual(calls, ["run", "rm"])

    def test_closing_removes_the_container_before_the_doors(self):
        order = []
        with unittest.mock.patch("localbench.sandboxes.docker.bounded", side_effect=lambda command, *_, **__: order.append(command[1]) or (0, b"", b"", False)):
            box = docker.create({}).open()
            box.doors = [unittest.mock.Mock(close=lambda: order.append("door"))]
            box.close()
        self.assertEqual(order, ["run", "rm", "door"])

    def test_a_container_tool_that_is_missing_is_said(self):
        with self.assertRaises(docker.SettingsError) as raised:
            docker.create({"command": ["no-such-container-tool"]}).open()
        self.assertIn("'no-such-container-tool' is not installed", str(raised.exception))

    def test_a_sandbox_that_does_not_start_is_said(self):
        refused = (125, b"", b"No such image: local-ai-bench-office", False)
        with unittest.mock.patch("localbench.sandboxes.docker.bounded", return_value=refused):
            with self.assertRaises(docker.SettingsError) as raised:
                docker.create({}).open()
        self.assertIn("the sandbox did not start: No such image", str(raised.exception))


class WhatIsReadFromTheSandbox(unittest.TestCase):
    """A program of the sandbox can print without end: the bench never keeps more than it said it would."""

    def python(self, code: str) -> list[str]:
        return [sys.executable, "-c", code]

    def test_a_program_that_prints_too_much_is_stopped(self):
        code, printed, _, cut = docker.bounded(self.python("import sys\nwhile True: sys.stdout.write('x' * 65536)"), most=300_000, seconds=30)
        self.assertEqual((code, len(printed), cut), (None, 300_000, True))

    def test_a_program_that_lasts_too_long_is_stopped(self):
        code, printed, _, cut = docker.bounded(self.python("import time; print('started', flush=True); time.sleep(60)"), seconds=2)
        self.assertEqual((code, printed.strip(), cut), (None, b"started", False))

    def test_what_a_program_reads_prints_and_says_in_error(self):
        code, printed, errors, cut = docker.bounded(
            self.python("import sys; sys.stdout.write(sys.stdin.read().upper()); sys.stderr.write('e' * 200000); sys.exit(3)"), given=b"given")
        self.assertEqual((code, printed, cut), (3, b"GIVEN", False))
        self.assertEqual(len(errors), docker.MOST_ERRORS)  # the rest of the errors is read and dropped
        code, printed, errors, _ = docker.bounded(self.python("import sys; print('out'); print('err', file=sys.stderr)"), together=True)
        self.assertEqual((code, sorted(printed.split()), errors), (0, [b"err", b"out"], b""))

    def test_too_much_to_read_is_an_error_of_the_sandbox_and_a_command_cut_says_so(self):
        box = docker.Container.__new__(docker.Container)
        box.tool, box.name = self.python("import sys\nwhile True: sys.stdout.write('x' * 65536)") + ["--"], "none"
        with self.assertRaises(OSError) as raised:
            box.call("anything", most=100_000)
        self.assertIn("too much to read", str(raised.exception))
        with unittest.mock.patch("localbench.sandboxes.docker.MOST_PRINTED", 100_000):
            code, printed = box.run(["anything"], 30)
        self.assertIsNone(code)
        self.assertTrue(printed.endswith(docker.CUT))
        self.assertEqual(len(printed), 100_000 + len(docker.CUT))


@unittest.skipUnless(REAL, "set BENCH_TEST_SANDBOX to try a real container")
class ARealContainer(ServerTest):
    PROBE = ("import socket, urllib.request\n"
             "print('model:', urllib.request.urlopen('http://127.0.0.1:8080/v1/models', timeout=20).read().decode())\n"
             "for name, action in (('address', lambda: socket.create_connection(('1.1.1.1', 443), timeout=5)),\n"
             "                     ('name', lambda: socket.getaddrinfo('example.org', 443)),\n"
             "                     ('system', lambda: open('/etc/written', 'w'))):\n"
             "    try:\n        action()\n        print(name, 'REACHED')\n"
             "    except OSError as error:\n        print(name, 'refused')\n"
             "open('made-inside.txt', 'w').write('hello')\n")

    def test_what_a_program_inside_can_reach(self):
        tool, image = REAL.split("|")
        candidate = openai.create({"url": self.url, "key_env": ""})
        box = docker.create({"command": tool.split(), "image": image}).open()
        self.addCleanup(box.close)
        box.put({"probe.py": self.PROBE.encode(), "start/notes.txt": b"to read"})
        box.door(candidate.forward)
        code, printed = box.run(["python3", "probe.py"], 60)
        self.assertEqual(code, 0, printed)
        self.assertIn('model: {"data": [{"id": "fake-model"}]}', printed)
        self.assertEqual([line for line in printed.splitlines() if "REACHED" in line], [])
        self.assertEqual(printed.count("refused"), 3)
        self.assertEqual(box.files()["made-inside.txt"], b"hello")
        self.assertEqual(box.asked(), [("GET", "/v1/models")])
        self.assertIsNone(box.run(["sleep", "30"], 2)[0])

    FREEZE = ("import os, signal\n"  # stops the server of the door without killing it, then prints without end
              "for process in os.listdir('/proc'):\n"
              "    if process.isdigit() and int(process) != os.getpid():\n"
              "        try:\n"
              "            if b'inside.py' in open(f'/proc/{process}/cmdline', 'rb').read():\n"
              "                os.kill(int(process), signal.SIGSTOP)\n"
              "                print('frozen', flush=True)\n"
              "        except OSError:\n            pass\n"
              "import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n")
    SEEN_INSIDE = ("import os\n"
                   "print('proxy:', [name for name in os.environ if 'proxy' in name.lower() and os.environ[name]])\n"
                   "print('owner:', os.stat('/work').st_uid, oct(os.stat('/work').st_mode & 0o777), os.getuid())\n"
                   "print('memory:', open('/sys/fs/cgroup/memory.max').read().strip(), open('/sys/fs/cgroup/memory.swap.max').read().strip())\n"
                   "open('/proc/1/fd/1', 'w').write('to the log of the container\\n')\n")

    def test_a_program_that_freezes_the_door_and_prints_without_end_does_not_hold_the_bench(self):
        """Seen in the review: the bench waited for ever, or kept in memory all that was printed."""
        tool, image = REAL.split("|")
        box = docker.create({"command": tool.split(), "image": image}).open()
        self.addCleanup(box.close)
        box.put({"freeze.py": self.FREEZE.encode()})
        box.door(openai.create({"url": self.url, "key_env": ""}).forward)
        with unittest.mock.patch("localbench.sandboxes.docker.MOST_PRINTED", 2 ** 20):
            code, printed = box.run(["python3", "freeze.py"], 60)
        self.assertIsNone(code)
        self.assertTrue(printed.startswith("frozen") and printed.endswith(docker.CUT), printed[:80])
        self.assertLess(len(printed), 2 ** 20 + 200)
        started = time.perf_counter()
        box.close()
        self.assertLess(time.perf_counter() - started, 30)
        _, listed, _, _ = docker.bounded(tool.split() + ["ps", "-a", "--format", "{{.Names}}"])
        self.assertNotIn(box.name, listed.decode())

    def test_what_the_container_tool_was_asked_is_what_a_program_inside_sees(self):
        """The same words do not mean the same to every tool: each promise is looked at from inside."""
        tool, image = REAL.split("|")
        with unittest.mock.patch.dict("os.environ", {"HTTPS_PROXY": "http://someone:password@proxy.example:3128"}):
            box = docker.create({"command": tool.split(), "image": image, "memory": "1g"}).open()
        self.addCleanup(box.close)
        box.put({"seen.py": self.SEEN_INSIDE.encode()})
        code, printed = box.run(["python3", "seen.py"], 60)
        self.assertEqual(code, 0, printed)
        self.assertIn("proxy: []", printed)
        self.assertIn("owner: 1000 0o700 1000", printed)
        self.assertIn(f"memory: {2 ** 30} 0", printed)  # the memory asked, and no swap on top
        _, logged, errors, _ = docker.bounded(tool.split() + ["logs", box.name])
        self.assertNotIn(b"to the log of the container", logged + errors)  # nothing a program prints is kept by the tool

    def test_a_page_is_tried_in_the_browser_of_the_sandbox(self):
        tool, image = REAL.split("|")
        box = docker.create({"command": tool.split(), "image": image}).open()
        self.addCleanup(box.close)
        if not tools.browser(box):
            self.skipTest("this image has no browser")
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


if __name__ == "__main__":
    unittest.main()
