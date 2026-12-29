"""Runs INSIDE the sandbox: opens a web page written by a model in a browser without a window, and plays a scenario.

A page written by a model is code written by a model: it is opened in the sandbox, never on the computer.
The browser is driven through its debugging pipe (the Chrome DevTools Protocol, JSON messages separated
by a zero byte): nothing to install besides the browser itself, which is the small Chromium without a
window ("headless shell") that the sandbox was built with. A whole browser (Edge, Chrome) is not used: started
inside a sandbox it waits for things it cannot have, and most of the time never opens the page.

    python3 drive_browser.py <scenario.json>

The scenario: {"page": "index.html", "prelude": "<JavaScript>", "steps": [{"name": ..., "do": "<JavaScript>"}
or {"reopen": true}]}. Each step is the body of an async function that returns true when the page behaves
as expected; the prelude is put before it. Prints {"browser": name or null, "results": {step name: true,
false, or the text of an error}}.

This file is copied into the sandbox as it is: standard library only, and no import from the bench.
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# The names a browser of the sandbox may have, on its path: Debian's, then the one of Chrome for Testing and Playwright.
BROWSERS = ("chromium-headless-shell", "chrome-headless-shell", "chromium", "chromium-browser", "google-chrome")
WORDS = ["--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--remote-debugging-pipe"]
STEP_SECONDS = 4
LOAD_SECONDS = 10


def found() -> str | None:
    """The browser of this sandbox, where it is, or None."""
    return next((place for place in map(shutil.which, BROWSERS) if place), None)


class Browser:
    def __init__(self, program: str):
        to_browser, self.out = os.pipe()
        self.inn, from_browser = os.pipe()
        # Its own folder, made the plain way: tempfile.mkdtemp closes the folder to everyone but the account, and in the
        # Windows sandbox that shuts out the sandbox itself.
        profile = Path(tempfile.gettempdir()) / f"browser-{os.getpid()}-{time.monotonic_ns()}"
        profile.mkdir(parents=True)
        words = [program, *WORDS, f"--user-data-dir={profile}"]
        quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":  # the browser is told which two handles are its orders and its answers, and gets only those
            import msvcrt
            handles = [msvcrt.get_osfhandle(to_browser), msvcrt.get_osfhandle(from_browser)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            start = subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})
            self.process = subprocess.Popen([*words, f"--remote-debugging-io-pipes={handles[0]},{handles[1]}", "about:blank"],
                                            startupinfo=start, **quiet)
        else:
            def pipes():  # the browser reads its orders on 3 and answers on 4
                spare_in, spare_out = os.dup(to_browser), os.dup(from_browser)
                os.dup2(spare_in, 3)
                os.dup2(spare_out, 4)

            self.process = subprocess.Popen([*words, "about:blank"], preexec_fn=pipes, close_fds=False, **quiet)
        os.close(to_browser)
        os.close(from_browser)
        self.sent, self.waiting, self.session, self.gone = 0, b"", None, False
        self.pieces: queue.Queue = queue.Queue()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self) -> None:
        """Reads what the browser answers, as it comes (a pipe cannot be waited on with a time limit on every system)."""
        try:
            while piece := os.read(self.inn, 65536):
                self.pieces.put(piece)
        except OSError:
            pass
        self.pieces.put(b"")  # the browser went away

    def messages(self, seconds: float):
        """The messages of the browser, as they come, for that long at most."""
        end = time.monotonic() + seconds
        while True:
            while b"\0" in self.waiting:
                one, self.waiting = self.waiting.split(b"\0", 1)
                yield json.loads(one)
            left = end - time.monotonic()
            if left <= 0 or self.gone:
                return
            try:
                piece = self.pieces.get(timeout=left)
            except queue.Empty:
                return
            if not piece:
                self.gone = True
                return
            self.waiting += piece

    def call(self, method: str, seconds: float = STEP_SECONDS, **parameters) -> dict:
        self.sent += 1
        order = {"id": self.sent, "method": method, "params": parameters}
        if self.session and not method.startswith("Target."):
            order["sessionId"] = self.session
        os.write(self.out, json.dumps(order).encode() + b"\0")
        for message in self.messages(seconds):
            if message.get("method") == "Page.javascriptDialogOpening":  # nobody is there to click: every dialog is accepted
                self.sent += 1
                os.write(self.out, json.dumps({"id": self.sent, "method": "Page.handleJavaScriptDialog", "params": {"accept": True},
                                               "sessionId": self.session}).encode() + b"\0")
            if message.get("id") == order["id"]:
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "error"))
                return message.get("result", {})
        raise TimeoutError(f"no answer to {method} in {seconds} s")

    def open(self, address: str) -> None:
        """A new tab on the page, in the same profile: what the page stored is still there."""
        self.session = None
        self.target = self.call("Target.createTarget", LOAD_SECONDS, url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=self.target, flatten=True)["sessionId"]
        self.call("Page.enable")
        self.call("Page.navigate", url=address)
        for _ in range(LOAD_SECONDS * 10):  # the page is ready when its scripts have run
            try:
                if self.evaluate("return document.readyState === 'complete' && location.href !== 'about:blank'", "") is True:
                    return
            except RuntimeError:
                pass  # asked while the page was changing
            list(self.messages(0.1))
        raise TimeoutError("the page did not finish loading")

    def close_tab(self) -> None:
        self.session = None
        self.call("Target.closeTarget", targetId=self.target)

    def evaluate(self, body: str, prelude: str):
        answer = self.call("Runtime.evaluate", expression=f"(async () => {{ {prelude}\n{body}\n}})()", awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in answer:
            details = answer["exceptionDetails"]
            raise RuntimeError((details.get("exception") or {}).get("description") or details.get("text") or "error in the page")
        return answer.get("result", {}).get("value")


def play(scenario: dict) -> dict:
    program = found()
    if not program:
        return {"browser": None, "results": {}}
    name = Path(program).stem
    address, results, browser = Path(scenario["page"]).resolve().as_uri(), {}, Browser(program)
    try:
        try:
            browser.open(address)
        except Exception as error:
            return {"browser": name, "results": {"the page opens": str(error)[:200]}}
        for step in scenario["steps"]:
            try:
                if step.get("reopen"):
                    browser.close_tab()
                    browser.open(address)
                else:
                    results[step["name"]] = browser.evaluate(step["do"], scenario.get("prelude", "")) is True
            except Exception as error:
                results[step.get("name", "the page opens again")] = str(error)[:200]
    finally:
        browser.process.kill()
    return {"browser": name, "results": results}


if __name__ == "__main__":
    if sys.argv[1] == "--version":  # how the browser of this sandbox names itself; nothing printed when there is none
        program = found()
        sys.exit(subprocess.call([program, "--version"]) if program else 1)
    print(json.dumps(play(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))))
