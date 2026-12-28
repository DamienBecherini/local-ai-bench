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
        self.assertEqual((status, FakeServer.listed), (404, []))
        self.assertIn("only /v1/ goes through the door", text)
        self.assertEqual(self.door.asked, [("GET", "/somewhere/else")])  # and what was asked is kept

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
    def test_what_the_container_is_started_with(self):
        done = unittest.mock.Mock(returncode=0, stdout=b"", stderr=b"")
        with unittest.mock.patch("localbench.sandboxes.docker.subprocess.run", return_value=done) as run:
            docker.create({"command": ["podman"], "image": "my-image"}).open()
        words = run.call_args.args[0]
        self.assertEqual(words[:2], ["podman", "run"])
        for expected in (["--pull", "never"], ["--network", "none"], ["--cap-drop", "ALL"], ["--security-opt", "no-new-privileges"],
                         ["--user", "1000:1000"], ["--read-only"]):  # an image is never downloaded by the bench
            self.assertIn(expected, [words[index:index + len(expected)] for index in range(len(words))])
        self.assertNotIn("-v", words)  # nothing of the computer is shared
        self.assertNotIn("--volume", words)
        self.assertNotIn("--mount", words)
        self.assertEqual(words[-3], "my-image")

    def test_a_container_tool_that_is_missing_is_said(self):
        with self.assertRaises(docker.SettingsError) as raised:
            docker.create({"command": ["no-such-container-tool"]}).open()
        self.assertIn("'no-such-container-tool' is not installed", str(raised.exception))

    def test_a_sandbox_that_does_not_start_is_said(self):
        refused = unittest.mock.Mock(returncode=125, stdout=b"", stderr=b"No such image: local-ai-bench-office")
        with unittest.mock.patch("localbench.sandboxes.docker.subprocess.run", return_value=refused):
            with self.assertRaises(docker.SettingsError) as raised:
                docker.create({}).open()
        self.assertIn("the sandbox did not start: No such image", str(raised.exception))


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
