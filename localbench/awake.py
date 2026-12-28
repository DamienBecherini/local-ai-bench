"""Keeps the computer awake while a trial runs.

A computer that goes to sleep freezes the trial: the model stops answering, the clock goes on, and the
times of the result are wrong. A laptop left alone does it by itself, often together with its screen.

One way per system, in WAYS: the name platform.system() gives -> a function that asks the system to stay
awake and returns the function that gives the usual behaviour back. A way that cannot work raises OSError.
Every way ends by itself when the bench ends, even killed: nothing stays awake behind it. To add a
system, add a function and its line in WAYS.
"""
from __future__ import annotations

import contextlib
import os
import platform
import subprocess
from typing import Callable, Iterator

REASON = "local-ai-bench: a trial is running"
HELPER_SECONDS = 0.3  # a helper program that cannot do its work says so and stops at once


def windows() -> Callable[[], None]:
    """Asks Windows, for this thread, to keep the system and the screen on: a laptop with modern standby
    goes to sleep with its screen, whatever else is asked."""
    import ctypes
    continuous, system, display = 0x80000000, 0x00000001, 0x00000002
    ask = ctypes.windll.kernel32.SetThreadExecutionState
    if not ask(continuous | system | display):
        raise OSError("SetThreadExecutionState refused")
    return lambda: ask(continuous) and None


def helper(command: list[str]) -> Callable[[], None]:
    """Starts a program of the system that holds the request for as long as it runs."""
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        process.wait(HELPER_SECONDS)
    except subprocess.TimeoutExpired:
        return lambda: process.terminate() or process.wait() and None
    raise OSError(f"{command[0]} stopped with code {process.returncode}")


def macos() -> Callable[[], None]:
    return helper(["caffeinate", "-d", "-i", "-w", str(os.getpid())])  # -w: until this process ends


def linux() -> Callable[[], None]:
    if "microsoft" in platform.release().lower():
        raise OSError("under WSL, Windows decides when the computer sleeps")
    return helper(["systemd-inhibit", "--what=idle:sleep", "--who=local-ai-bench", f"--why={REASON}",
                   "tail", f"--pid={os.getpid()}", "-f", "/dev/null"])  # tail --pid: until this process ends


WAYS: dict[str, Callable[[], Callable[[], None]]] = {"Windows": windows, "Darwin": macos, "Linux": linux}


@contextlib.contextmanager
def kept() -> Iterator[bool]:
    """Around a trial. Gives True when the system agreed to stay awake, False when the bench could not ask."""
    try:
        release = WAYS[platform.system()]()
    except (KeyError, OSError, AttributeError):
        release = None
    try:
        yield release is not None
    finally:
        if release:
            release()
