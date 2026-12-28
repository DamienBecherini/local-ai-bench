"""Sandbox adapter: a container without network (Docker, Podman, or any command that takes the same words).

What it guarantees, and how:

    files      the container sees no file of the computer. Nothing is shared: the files of a task are
               copied in, the result is copied out, both through the pipe of a command. The bench keeps
               what comes out in memory and never runs it.
    network    none (--network none). The only way out is the door (localbench/door.py), which the
               bench holds and which leads to the candidate only.
    rights     a user that is not root, no capability, no new privilege, a read-only system; what is
               written lives in memory and disappears with the container.
    limits     memory (no swap on top), processors, number of processes, and a lifetime: a forgotten
               container stops. What the container prints is kept nowhere by the container tool, and the
               bench stops reading what a command prints, or the files it leaves, past a fixed size.

Settings, from the [sandbox] table:

    command    how the container tool is called: ["docker"], ["podman"], ["wsl", "-e", "docker"]...
    image      the image to run, built on this computer and never downloaded by the bench (--pull never):
               it holds the agent tool, python3, tar and timeout
    memory, cpus, processes, lifetime   the limits
"""
from __future__ import annotations

import io
import subprocess
import tarfile
import threading
import uuid
from pathlib import Path

from ..door import Answer, Door
from ..ports import SettingsError

DEFAULTS = {"command": ["docker"], "image": "local-ai-bench-office", "memory": "4g", "cpus": 4, "processes": 512, "lifetime": 7200}
USER, HOME, WORK = "1000:1000", "/home/bench", "/work"
INSIDE = Path(__file__).with_name("inside.py")
DOOR_PORT = 8080
MOST_BYTES_OUT = 200 * 2 ** 20  # what a task leaves is small; the bench stops reading the files past this
MOST_PRINTED = 20 * 2 ** 20  # what an agent tool prints for one task is a few hundred kilobytes
MOST_ERRORS = 64 * 2 ** 10
CUT = "\n[the bench stopped reading: too much was printed]\n"
# How each container tool is asked for a folder that lives in memory and belongs to the user of the sandbox.
# The tool is known by its name in the command; one that is not listed is given the words of Docker.
FOLDERS = {"docker": ["--tmpfs", "{path}:exec,size=512m,uid={uid},gid={gid},mode=700"],
           "podman": ["--mount", "type=tmpfs,destination={path},tmpfs-size=512m,tmpfs-mode=700,U=true"]}
# A proxy set for the container tool would enter the sandbox with its password: these are emptied.
NOT_PASSED = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "FTP_PROXY")


def tool_named(command: list[str]) -> str:
    """The container tool a command calls ("docker" in ["wsl", "-e", "docker"]), or "" when it is not one of FOLDERS."""
    names = [Path(str(word)).stem.lower() for word in command]
    return next((name for name in names if name in FOLDERS), "")


def archive(files: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name, content in files.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(content), 0o644
            tar.addfile(entry, io.BytesIO(content))
    return data.getvalue()


def unpack(data: bytes) -> dict[str, bytes]:
    """The regular files of an archive, read into memory: nothing that comes out of a sandbox is written to the disk.
    A name that is not text (a program can give a file any bytes for a name) is read with the mark of a wrong character."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r") as tar:
        for entry in tar:
            if entry.isfile():
                name = entry.name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
                files[name.removeprefix("./")] = tar.extractfile(entry).read()
    return files


def bounded(command: list[str], given: bytes | None = None, seconds: float = 120, most: int | None = None,
            together: bool = False) -> tuple[int | None, bytes, bytes, bool]:
    """Runs a program of this computer that speaks for the sandbox, and never keeps more than `most` bytes of
    what it prints: past that, or past `seconds`, the program is stopped. Returns its exit code (None when it
    was stopped), what it printed, its errors (with what it printed when `together`), and whether it was cut."""
    most = MOST_PRINTED if most is None else most
    process = subprocess.Popen(command, stdin=subprocess.PIPE if given is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT if together else subprocess.PIPE)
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

    late = threading.Timer(seconds, stop)
    late.start()
    helpers = [threading.Thread(target=work, daemon=True) for work, wanted in ((feed, given is not None), (listen, not together)) if wanted]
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
        late.cancel()
        if process.poll() is None and (cut or stopped.is_set()):
            process.kill()
        process.wait()
        for helper in helpers:
            helper.join(5)
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe:
                try:
                    pipe.close()
                except (OSError, ValueError):
                    pass
    return (None if stopped.is_set() else process.returncode), bytes(printed), bytes(errors), cut


class Container:
    """One sandbox, opened for one task."""

    def __init__(self, settings: dict):
        self.tool = [str(word) for word in settings["command"]]
        self.name, self.doors = "local-ai-bench-" + uuid.uuid4().hex[:12], []
        uid, gid = USER.split(":")
        folders = [word.format(path=path, uid=uid, gid=gid) for path in (WORK, HOME, "/tmp")
                   for word in FOLDERS[tool_named(self.tool) or "docker"]]
        emptied = [word for name in NOT_PASSED for variable in (name, name.lower()) for word in ("--env", f"{variable}=")]
        try:
            code, _, errors = self.call(
                "run", "-d", "--rm", "--init", "--pull", "never", "--name", self.name, "--network", "none", "--read-only",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", USER, "--log-driver", "none",
                "--memory", str(settings["memory"]), "--memory-swap", str(settings["memory"]), "--cpus", str(settings["cpus"]),
                "--pids-limit", str(settings["processes"]), "--env", f"HOME={HOME}", *emptied, "--workdir", WORK, *folders,
                settings["image"], "sleep", str(settings["lifetime"]))
        except BaseException:  # stopped by the person, or too slow: the container may have started all the same
            self.remove()
            raise
        if code:
            self.remove()
            raise SettingsError(f"the sandbox did not start: {errors.decode('utf-8', 'replace').strip()[:300]}")

    def call(self, *words: str, given: bytes | None = None, seconds: float = 120, most: int | None = None) -> tuple[int, bytes, bytes]:
        """Asks the container tool. Returns the exit code, what was printed and the errors; raises OSError when
        the tool did not answer in time or printed more than `most`."""
        try:
            code, printed, errors, cut = bounded(self.tool + list(words), given, seconds, most)
        except FileNotFoundError:
            raise SettingsError(f"'{self.tool[0]}' is not installed, or not in the PATH: the sandbox needs it") from None
        if code is None:
            raise OSError("the sandbox gave too much to read" if cut else f"the container tool did not answer in {seconds:.0f} s")
        return code, printed, errors

    def remove(self) -> None:
        try:
            bounded(self.tool + ["rm", "-f", self.name], seconds=60)
        except OSError:
            pass  # no container tool: nothing was started

    def inside(self, *command: str, folder: str = WORK, environment: dict | None = None) -> list[str]:
        variables = [word for name, value in (environment or {}).items() for word in ("--env", f"{name}={value}")]
        return ["exec", "-i", "--workdir", folder] + variables + [self.name] + list(command)

    def put(self, files: dict[str, bytes], folder: str = WORK) -> None:
        code, _, errors = self.call(*self.inside("tar", "-x", "-C", folder), given=archive(files))
        if code:
            raise OSError(f"files could not be copied into the sandbox: {errors.decode('utf-8', 'replace')[:300]}")

    def files(self, folder: str = WORK) -> dict[str, bytes]:
        code, printed, _ = self.call(*self.inside("tar", "-c", "-C", folder, "."), most=MOST_BYTES_OUT)
        if code:
            raise OSError("the files of the sandbox could not be read")
        return unpack(printed)

    def run(self, command: list[str], seconds: int, environment: dict | None = None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Returns its exit code (None when it was stopped: at the time
        limit, or because it printed more than the bench reads) and what it printed."""
        words = self.inside("timeout", "-s", "KILL", str(seconds), *command, environment=environment)
        code, printed, _, cut = bounded(self.tool + words, seconds=seconds + 30, together=True)
        return (None if code == 137 else code), printed.decode("utf-8", "replace") + (CUT if cut else "")

    def door(self, answer: Answer) -> str:
        """Opens the way out and returns its address as seen from inside."""
        self.put({".door/inside.py": INSIDE.read_bytes()}, HOME)
        process = subprocess.Popen(self.tool + self.inside("python3", f"{HOME}/.door/inside.py", str(DOOR_PORT)),
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.doors.append(Door(process, answer))
        return f"http://127.0.0.1:{DOOR_PORT}"

    def asked(self) -> list[tuple[str, str]]:
        return [request for door in self.doors for request in door.asked]

    def close(self) -> None:
        """The container first: everything inside stops, a program that froze the door included."""
        try:
            self.remove()
        finally:
            for door in self.doors:
                door.close()


class Docker:
    def __init__(self, settings: dict):
        self.settings = {**DEFAULTS, **settings}
        if not self.settings["image"]:
            raise SettingsError("the [sandbox] table names no image")

    def describe(self) -> dict:
        """Nothing here is copied from what the person typed: a command or an image can name a computer."""
        return {"adapter": "docker", "tool": tool_named(self.settings["command"]) or "other",
                "image": self.settings["image"] if self.settings["image"] == DEFAULTS["image"] else "other",
                "network": "none", "files": "copied in, nothing shared", "user": "not root, no capability, read-only system",
                "limits": {name: self.settings[name] for name in ("memory", "cpus", "processes")}}

    def open(self) -> Container:
        return Container(self.settings)


def create(settings: dict) -> Docker:
    return Docker(settings)
