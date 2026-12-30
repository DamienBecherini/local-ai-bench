"""What the sandbox adapters share: reading what a program of a sandbox prints without ever trusting it.

A program a model controls can print without end, or never stop. The bench keeps a bounded number of bytes
and waits a bounded time; past either, the program is stopped. This file is no adapter (it has no `create`).
"""
from __future__ import annotations

import threading
from typing import Callable

MOST_PRINTED = 20 * 2 ** 20  # what an agent tool prints for one task is a few hundred kilobytes
MOST_BYTES_OUT = 200 * 2 ** 20  # what a task leaves is small; the bench stops reading the files past this
MOST_ERRORS = 64 * 2 ** 10
CUT = "\n[the bench stopped reading: too much was printed]\n"


def watch(process, given: bytes | None = None, seconds: float = 120, most: int = MOST_PRINTED,
          given_up: Callable[[], bool] | None = None) -> tuple[int | None, bytes, bytes, bool]:
    """Reads a started program to its end. `process` is a subprocess.Popen or looks like one: stdout, stdin
    and stderr (None when not piped), kill(), poll(), wait(), returncode. `given_up`, asked every second: True
    stops the program before its time. Returns its exit code (None when the bench stopped it), what it printed (`most` bytes at most), its errors, and whether what it printed was cut."""
    stopped, errors = threading.Event(), bytearray()

    def stop() -> None:
        stopped.set()
        process.kill()

    def feed() -> None:
        try:
            process.stdin.write(given)
            process.stdin.close()
        except (OSError, ValueError):
            pass  # the program went away before it read everything

    def listen() -> None:
        while piece := process.stderr.read(65536):
            errors.extend(piece[:max(0, MOST_ERRORS - len(errors))])  # the rest is read and dropped

    def look() -> None:
        while not over.wait(1):
            if given_up():
                return stop()

    late, over = threading.Timer(seconds, stop), threading.Event()
    late.start()
    if given_up:
        threading.Thread(target=look, daemon=True).start()
    helpers = [threading.Thread(target=work, daemon=True)
               for work, wanted in ((feed, given is not None and process.stdin is not None), (listen, process.stderr is not None)) if wanted]
    for helper in helpers:
        helper.start()
    printed, cut = bytearray(), False
    try:
        while piece := process.stdout.read(65536):
            if len(printed) + len(piece) > most:
                printed.extend(piece[:most - len(printed)])
                cut = True
                stop()
                break
            printed.extend(piece)
    finally:
        if process.poll() is None and (cut or stopped.is_set()):
            process.kill()
        process.wait()  # a program that closed what it prints and goes on is still under the time limit
        late.cancel()
        over.set()
        for helper in helpers:
            helper.join(5)
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe:
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass
    return (None if stopped.is_set() else process.returncode), bytes(printed), bytes(errors), cut
