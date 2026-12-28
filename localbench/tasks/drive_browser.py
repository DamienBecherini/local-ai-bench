"""Runs INSIDE the sandbox: opens a web page written by a model in a headless Chromium, and plays a scenario.

A page written by a model is code written by a model: it is opened in the sandbox, never on the computer.
The browser is driven through its debugging pipe (the Chrome DevTools Protocol, JSON messages separated
by a zero byte): nothing to install besides the browser itself.

    python3 drive_browser.py <scenario.json>

The scenario: {"page": "index.html", "prelude": "<JavaScript>", "steps": [{"name": ..., "do": "<JavaScript>"}
or {"reopen": true}]}. Each step is the body of an async function that returns true when the page behaves
as expected; the prelude is put before it. Prints {"browser": name or null, "results": {step name: true,
false, or the text of an error}}.

This file is copied into the sandbox as it is: standard library only, and no import from the bench.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BROWSERS = ("chromium-headless-shell", "chromium", "chromium-browser", "google-chrome")
STEP_SECONDS = 4
LOAD_SECONDS = 10


class Browser:
    def __init__(self, program: str):
        to_browser, self.out = os.pipe()
        self.inn, from_browser = os.pipe()

        def pipes():  # the browser reads its orders on 3 and answers on 4
            spare_in, spare_out = os.dup(to_browser), os.dup(from_browser)
            os.dup2(spare_in, 3)
            os.dup2(spare_out, 4)

        self.process = subprocess.Popen(
            [program, "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--remote-debugging-pipe",
             f"--user-data-dir={tempfile.mkdtemp(prefix='browser-')}", "about:blank"],
            preexec_fn=pipes, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(to_browser)
        os.close(from_browser)
        self.sent, self.waiting, self.session = 0, b"", None

    def messages(self, seconds: float):
        """The messages of the browser, as they come, for that long at most."""
        end = time.monotonic() + seconds
        while True:
            while b"\0" in self.waiting:
                one, self.waiting = self.waiting.split(b"\0", 1)
                yield json.loads(one)
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.inn], [], [], left)[0]:
                return
            piece = os.read(self.inn, 65536)
            if not piece:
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
        self.target = self.call("Target.createTarget", url="about:blank")["targetId"]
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
    program = next((name for name in BROWSERS if shutil.which(name)), None)
    if not program:
        return {"browser": None, "results": {}}
    address, results, browser = Path(scenario["page"]).resolve().as_uri(), {}, Browser(program)
    try:
        try:
            browser.open(address)
        except Exception as error:
            return {"browser": program, "results": {"the page opens": str(error)[:200]}}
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
    return {"browser": program, "results": results}


if __name__ == "__main__":
    if sys.argv[1] == "--version":  # how the browser of this sandbox names itself; nothing printed when there is none
        found = next((name for name in BROWSERS if shutil.which(name)), None)
        sys.exit(subprocess.call([found, "--version"]) if found else 1)
    print(json.dumps(play(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))))
