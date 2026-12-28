"""Sandbox adapter: a container without network (Docker, Podman, or any command that takes the same words).

What it guarantees, and how:

    files      the container sees no file of the computer. Nothing is shared: the files of a task are
               copied in, the result is copied out, both through the pipe of a command. The bench keeps
               what comes out in memory and never runs it.
    network    none (--network none). The only way out is the door (localbench/door.py), which the
               bench holds and which leads to the candidate only.
    rights     a user that is not root, no capability, no new privilege, a read-only system; what is
               written lives in memory and disappears with the container.
    limits     memory, processors, number of processes, and a lifetime: a forgotten container stops.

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
import uuid
from pathlib import Path

from ..door import Answer, Door
from ..ports import SettingsError

DEFAULTS = {"command": ["docker"], "image": "local-ai-bench-office", "memory": "4g", "cpus": 4, "processes": 512, "lifetime": 7200}
USER, HOME, WORK = "1000:1000", "/home/bench", "/work"
INSIDE = Path(__file__).with_name("inside.py")
DOOR_PORT = 8080
MOST_BYTES_OUT = 200 * 2 ** 20  # what a task leaves is small; more than this is not read into memory


def archive(files: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name, content in files.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(content), 0o644
            tar.addfile(entry, io.BytesIO(content))
    return data.getvalue()


def unpack(data: bytes) -> dict[str, bytes]:
    """The regular files of an archive, read into memory: nothing that comes out of a sandbox is written to the disk."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r") as tar:
        for entry in tar:
            if entry.isfile():
                files[entry.name.removeprefix("./")] = tar.extractfile(entry).read()
    return files


class Container:
    """One sandbox, opened for one task."""

    def __init__(self, settings: dict):
        self.tool = [str(word) for word in settings["command"]]
        self.name, self.doors = "local-ai-bench-" + uuid.uuid4().hex[:12], []
        memory = f"size=512m,uid={USER.split(':')[0]},gid={USER.split(':')[1]},mode=700"
        started = self.call("run", "-d", "--rm", "--init", "--pull", "never", "--name", self.name, "--network", "none", "--read-only",
                            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", USER,
                            "--memory", str(settings["memory"]), "--cpus", str(settings["cpus"]),
                            "--pids-limit", str(settings["processes"]), "--env", f"HOME={HOME}", "--workdir", WORK,
                            "--tmpfs", f"{WORK}:exec,{memory}", "--tmpfs", f"{HOME}:exec,{memory}", "--tmpfs", f"/tmp:exec,{memory}",
                            settings["image"], "sleep", str(settings["lifetime"]))
        if started.returncode:
            raise SettingsError(f"the sandbox did not start: {started.stderr.decode('utf-8', 'replace').strip()[:300]}")

    def call(self, *words: str, given: bytes | None = None, seconds: float = 120) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(self.tool + list(words), input=given, capture_output=True, timeout=seconds)
        except FileNotFoundError:
            raise SettingsError(f"'{self.tool[0]}' is not installed, or not in the PATH: the sandbox needs it") from None

    def inside(self, *command: str, folder: str = WORK, environment: dict | None = None) -> list[str]:
        variables = [word for name, value in (environment or {}).items() for word in ("--env", f"{name}={value}")]
        return ["exec", "-i", "--workdir", folder] + variables + [self.name] + list(command)

    def put(self, files: dict[str, bytes], folder: str = WORK) -> None:
        done = self.call(*self.inside("tar", "-x", "-C", folder), given=archive(files))
        if done.returncode:
            raise OSError(f"files could not be copied into the sandbox: {done.stderr.decode('utf-8', 'replace')[:300]}")

    def files(self, folder: str = WORK) -> dict[str, bytes]:
        done = self.call(*self.inside("tar", "-c", "-C", folder, "."))
        if done.returncode or len(done.stdout) > MOST_BYTES_OUT:
            raise OSError("the files of the sandbox could not be read")
        return unpack(done.stdout)

    def run(self, command: list[str], seconds: int, environment: dict | None = None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Returns its exit code (None when it was stopped at the time
        limit) and what it printed."""
        words = self.inside("timeout", "-s", "KILL", str(seconds), *command, environment=environment)
        try:
            done = subprocess.run(self.tool + words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=seconds + 30)
        except subprocess.TimeoutExpired as late:
            return None, (late.stdout or b"").decode("utf-8", "replace")
        return (None if done.returncode == 137 else done.returncode), done.stdout.decode("utf-8", "replace")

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
        for door in self.doors:
            door.close()
        self.call("rm", "-f", self.name)


class Docker:
    def __init__(self, settings: dict):
        self.settings = {**DEFAULTS, **settings}
        if not self.settings["image"]:
            raise SettingsError("the [sandbox] table names no image")

    def describe(self) -> dict:
        return {"adapter": "docker", "tool": Path(self.settings["command"][-1]).name, "image": self.settings["image"],
                "network": "none", "files": "copied in, nothing shared", "user": "not root, no capability, read-only system",
                "limits": {name: self.settings[name] for name in ("memory", "cpus", "processes")}}

    def open(self) -> Container:
        return Container(self.settings)


def create(settings: dict) -> Docker:
    return Docker(settings)
