"""Sandbox adapter: a Windows AppContainer, for a Windows computer without Docker nor Podman.

STATE, 28 December 2026: NOT USABLE YET. The sandbox itself works and holds (the image is built, python,
node and `opencode --version` run inside, and the five probes of build() are refused). But `opencode run`
stops inside it: OpenCode 1.19.6 asks Windows about the root of the drive (lstat 'C:\\'), which an
AppContainer may not see. Showing the box as a drive of its own (drive(), below) is not enough: OpenCode
goes back to the real path first. Also seen: the file commands of Windows PowerShell 5.1 fail inside (its
list of drives cannot be built), while cmd, python and node work. What is left to try needs an
administrator once: letting this AppContainer read the attributes of the root of the drive.

An AppContainer is what Windows gives the applications of its Store to run in: a program started in one
reaches only what was opened to it by name. This adapter opens nothing but two folders.

What it guarantees, and how:

    files      a program of the sandbox reads and writes its own folder (the files of the task, a home
               folder) and reads the tools of the image. The profile of the person, the other disks and
               the folders of the other programs refuse it. What the agent left is read into memory once
               everything it started has been stopped, and links are not followed.
    network    none: the AppContainer is given no capability, so Windows refuses the internet, the local
               network and the programs of this computer. Two programs of the sandbox can talk to each
               other on 127.0.0.1: that is how the agent tool reaches the door (localbench/door.py).
    rights     the lowest Windows knows (low integrity, no capability). The image cannot be changed
               from inside: a task finds the tools as they were built.
    limits     memory and number of processes, for all the programs of a task together; all of them
               stop when the task ends, or when the bench does.

What it does NOT guarantee, compared with a container: the programs of the sandbox run on Windows
itself. They can read the system folders and see the name of the Windows account, and no limit is put on
the processor.

The image is a folder, built once from what is installed on the computer (nothing is downloaded):

    python -m localbench.sandboxes.appcontainer

Settings, from the [sandbox] table:

    image      the folder of the image; empty: local-ai-bench\\image in the local application data
    memory, processes   the limits
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..door import Answer, Door
from ..ports import SettingsError
from .reading import CUT, MOST_BYTES_OUT, MOST_PRINTED, watch

DEFAULTS = {"image": "", "memory": "4g", "processes": 512}
PROFILE = "local-ai-bench.sandbox"  # the name Windows knows this sandbox by
INSIDE = Path(__file__).with_name("inside.py")
DESCRIPTION = "image.json"  # in the image: what it was built from
UNITS = {"k": 2 ** 10, "m": 2 ** 20, "g": 2 ** 30}
# The programs the bench calls by a name, and where the image keeps them.
PROGRAMS = {"python3": "python/python.exe", "python": "python/python.exe", "node": "node.exe", "opencode": "opencode.exe", "rg": "rg.exe"}
ON_THE_PATH = ("", "python")  # folders of the image where a program of the sandbox finds its tools
# What a program of the sandbox is told about the computer, and nothing else of the environment of the person.
KEPT = ("SystemRoot", "SystemDrive", "ComSpec", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "ProgramFiles", "ProgramData")
HOME_FOLDERS = {"APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local", "TEMP": "tmp", "TMP": "tmp",
                "XDG_CONFIG_HOME": ".x/config", "XDG_DATA_HOME": ".x/data", "XDG_STATE_HOME": ".x/state", "XDG_CACHE_HOME": ".x/cache"}
NOT_FOUND = 127  # the exit code a shell gives for a program that does not exist


# ---------------------------------------------------------------------------------------------------
# Windows, called directly: the standard library starts no program in an AppContainer.

if sys.platform == "win32":
    import ctypes.wintypes as wt
    import msvcrt

    class SECURITY_CAPABILITIES(ctypes.Structure):
        _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.c_void_p), ("CapabilityCount", wt.DWORD), ("Reserved", wt.DWORD)]

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                    ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                    ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
                    ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD), ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]

    class STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]

    class BASIC_LIMITS(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wt.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

    class EXTENDED_LIMITS(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC_LIMITS), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    # The functions called, each with what it takes: a handle is 64 bits wide and must be declared as one.
    SHAPES = {
        "userenv": {"CreateAppContainerProfile": (ctypes.c_long, [wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(ctypes.c_void_p)]),
                    "DeriveAppContainerSidFromAppContainerName": (ctypes.c_long, [wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]),
                    "GetAppContainerFolderPath": (ctypes.c_long, [wt.LPCWSTR, ctypes.POINTER(wt.LPWSTR)]),
                    "DeleteAppContainerProfile": (ctypes.c_long, [wt.LPCWSTR])},
        "advapi32": {"ConvertSidToStringSidW": (wt.BOOL, [ctypes.c_void_p, ctypes.POINTER(wt.LPWSTR)])},
        "kernel32": {"InitializeProcThreadAttributeList": (wt.BOOL, [ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]),
                     "UpdateProcThreadAttribute": (wt.BOOL, [ctypes.c_void_p, wt.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                                                             ctypes.c_void_p, ctypes.c_void_p]),
                     "DeleteProcThreadAttributeList": (None, [ctypes.c_void_p]),
                     "CreateProcessW": (wt.BOOL, [wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL, wt.DWORD, ctypes.c_void_p,
                                                  wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION)]),
                     "CreateJobObjectW": (wt.HANDLE, [ctypes.c_void_p, wt.LPCWSTR]),
                     "SetInformationJobObject": (wt.BOOL, [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]),
                     "AssignProcessToJobObject": (wt.BOOL, [wt.HANDLE, wt.HANDLE]),
                     "TerminateJobObject": (wt.BOOL, [wt.HANDLE, wt.UINT]),
                     "TerminateProcess": (wt.BOOL, [wt.HANDLE, wt.UINT]),
                     "ResumeThread": (wt.DWORD, [wt.HANDLE]),
                     "WaitForSingleObject": (wt.DWORD, [wt.HANDLE, wt.DWORD]),
                     "GetExitCodeProcess": (wt.BOOL, [wt.HANDLE, ctypes.POINTER(wt.DWORD)]),
                     "CloseHandle": (wt.BOOL, [wt.HANDLE]),
                     "GetLogicalDrives": (wt.DWORD, []),
                     "DefineDosDeviceW": (wt.BOOL, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR])}}
    WINDOWS: dict = {}

    def library(name: str):
        if name not in WINDOWS:
            WINDOWS[name] = ctypes.WinDLL(name, use_last_error=True)
            for function, (result, takes) in SHAPES[name].items():
                getattr(WINDOWS[name], function).restype, getattr(WINDOWS[name], function).argtypes = result, takes
        return WINDOWS[name]

SECURITY_CAPABILITIES_ATTRIBUTE, HANDLE_LIST_ATTRIBUTE = 0x00020009, 0x00020002
USE_GIVEN_HANDLES = 0x100
STARTED_WITH = 0x00080000 | 0x00000400 | 0x08000000 | 0x00000004  # extended start information, Unicode environment, no window, suspended
KILL_WITH_THE_JOB, MEMORY_OF_THE_JOB, NUMBER_OF_PROCESSES = 0x2000, 0x200, 0x8
EXTENDED_LIMITS_CLASS, UI_RESTRICTIONS_CLASS = 9, 4
EVERY_UI_RESTRICTION = 0xFF  # no clipboard, no window of another program, no change of the display, no shutdown
FOREVER, ENDED = 0xFFFFFFFF, 0
REMOVE_THIS_ONE = 0x2 | 0x4  # DefineDosDevice: remove the definition, and only if it is the one given


def failure(what: str) -> OSError:
    return OSError(f"{what}: {ctypes.FormatError(ctypes.get_last_error()).strip()}")


def profile() -> tuple[ctypes.c_void_p, str, Path]:
    """The AppContainer of the bench, created the first time: its identifier, the same as text, and its own folder."""
    userenv, sid = library("userenv"), ctypes.c_void_p()
    if userenv.CreateAppContainerProfile(PROFILE, PROFILE, "Where local-ai-bench lets a model work", None, 0, ctypes.byref(sid)):
        if userenv.DeriveAppContainerSidFromAppContainerName(PROFILE, ctypes.byref(sid)):  # it exists already
            raise SettingsError("Windows gave no AppContainer to the bench (Windows 10 or later is needed)")
    text, folder = wt.LPWSTR(), wt.LPWSTR()
    if not library("advapi32").ConvertSidToStringSidW(sid, ctypes.byref(text)) or userenv.GetAppContainerFolderPath(text.value, ctypes.byref(folder)):
        raise SettingsError("Windows gave no folder to the AppContainer of the bench")
    return sid, text.value, Path(folder.value)


def drive(folder: Path) -> str:
    """Shows a folder as a drive of its own ("Y:"), for this Windows session and without any administrator right.
    A program of the sandbox may not look at the root of the real drive, and some need to (OpenCode stops there):
    on this drive the root is the folder of the box."""
    kernel = library("kernel32")
    used = kernel.GetLogicalDrives()
    for index in range(25, 2, -1):  # from Z: down to D:
        letter = f"{chr(ord('A') + index)}:"
        if not used >> index & 1 and kernel.DefineDosDeviceW(0, letter, str(folder)):
            return letter
    raise OSError("no drive letter is free for the sandbox")


def job(memory: int = 0, processes: int = 0):
    """A group of programs that stop together, and when the bench stops: whatever a program starts stays in it."""
    kernel = library("kernel32")
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise failure("no job object")
    limits = EXTENDED_LIMITS()
    limits.BasicLimitInformation.LimitFlags = KILL_WITH_THE_JOB | (MEMORY_OF_THE_JOB if memory else 0) | (NUMBER_OF_PROCESSES if processes else 0)
    limits.BasicLimitInformation.ActiveProcessLimit, limits.JobMemoryLimit = processes, memory
    restrictions = wt.DWORD(EVERY_UI_RESTRICTION)
    if not kernel.SetInformationJobObject(handle, EXTENDED_LIMITS_CLASS, ctypes.byref(limits), ctypes.sizeof(limits)) \
            or not kernel.SetInformationJobObject(handle, UI_RESTRICTIONS_CLASS, ctypes.byref(restrictions), ctypes.sizeof(restrictions)):
        raise failure("the limits of the sandbox were refused")
    return handle


class Started:
    """A program running in the AppContainer, seen as subprocess.Popen shows one: stdin (when `fed`), stdout
    (with the errors), kill(), poll(), wait(), returncode. `whole`: kill() stops everything in its job with it."""

    def __init__(self, sid, group, command: list[str], folder: Path, environment: dict, fed: bool = False, whole: bool = True):
        kernel = library("kernel32")
        self.group, self.whole, self.returncode, self.stderr = group, whole, None, None
        reading, writing = os.pipe()
        given, giving = os.pipe() if fed else (os.open(os.devnull, os.O_RDONLY), None)
        handles = (wt.HANDLE * 2)(msvcrt.get_osfhandle(given), msvcrt.get_osfhandle(writing))
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        capabilities, size = SECURITY_CAPABILITIES(sid, None, 0, 0), ctypes.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        start, made = STARTUPINFOEXW(), PROCESS_INFORMATION()
        start.StartupInfo.cb, start.StartupInfo.dwFlags = ctypes.sizeof(start), USE_GIVEN_HANDLES
        start.StartupInfo.hStdInput, start.StartupInfo.hStdOutput, start.StartupInfo.hStdError = handles[0], handles[1], handles[1]
        start.lpAttributeList = ctypes.addressof(attributes)
        block = ctypes.create_unicode_buffer("".join(f"{name}={value}\0" for name, value in sorted(environment.items())) + "\0")
        try:
            # Only these two handles go to the program, whatever else the bench holds open at that moment.
            if not kernel.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)) \
                    or not kernel.UpdateProcThreadAttribute(attributes, 0, SECURITY_CAPABILITIES_ATTRIBUTE, ctypes.byref(capabilities),
                                                            ctypes.sizeof(capabilities), None, None) \
                    or not kernel.UpdateProcThreadAttribute(attributes, 0, HANDLE_LIST_ATTRIBUTE, handles, ctypes.sizeof(handles), None, None):
                raise failure("the program could not be prepared")
            if not kernel.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, True, STARTED_WITH,
                                         block, str(folder), ctypes.byref(start), ctypes.byref(made)):
                raise failure(f"'{PureWindowsPath(command[0]).name}' did not start in the sandbox")
            self.handle = made.hProcess
            if not kernel.AssignProcessToJobObject(group, made.hProcess):  # it has not run yet: it was started suspended
                error = failure("the program could not be put with the others of the sandbox")
                kernel.TerminateProcess(made.hProcess, 1)
                kernel.CloseHandle(made.hProcess), kernel.CloseHandle(made.hThread)
                raise error
            kernel.ResumeThread(made.hThread)
            kernel.CloseHandle(made.hThread)
        except OSError:
            for end in (reading, giving):
                if end is not None:
                    os.close(end)
            raise
        finally:
            kernel.DeleteProcThreadAttributeList(attributes)
            os.close(writing), os.close(given)  # the ends of the program: the bench keeps the other two
        self.stdout = os.fdopen(reading, "rb", buffering=0)
        self.stdin = os.fdopen(giving, "wb", buffering=0) if fed else None

    def poll(self) -> int | None:
        return self.wait(0)

    def wait(self, seconds: float | None = None) -> int | None:
        if self.returncode is None and self.handle:
            kernel = library("kernel32")
            if kernel.WaitForSingleObject(self.handle, FOREVER if seconds is None else int(seconds * 1000)) == ENDED:
                code = wt.DWORD()
                kernel.GetExitCodeProcess(self.handle, ctypes.byref(code))
                self.returncode = code.value
                kernel.CloseHandle(self.handle)
                self.handle = None
        return self.returncode

    def kill(self) -> None:
        if self.handle:
            if self.whole:
                library("kernel32").TerminateJobObject(self.group, 1)
            else:
                library("kernel32").TerminateProcess(self.handle, 1)


# ---------------------------------------------------------------------------------------------------
# The sandbox.

def inside_the_folder(name: str) -> PurePosixPath:
    """A file name given to put(), as a path that stays in the folder: no drive, no way up, no stream of another file."""
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or not path.parts or any(part in ("..", ".") or ":" in part for part in path.parts):
        raise OSError(f"'{name[:80]}' is not a file name of the work folder")
    return path


def left_in(folder: Path) -> dict[str, bytes]:
    """The regular files of a folder, read into memory. A link is not followed, whatever it points to: a program
    of the sandbox cannot read the files of the person, but the bench can, and must not do it in its place."""
    files, total, waiting = {}, 0, [folder]
    while waiting:
        with os.scandir(waiting.pop()) as entries:
            for entry in entries:
                seen = entry.stat(follow_symlinks=False)
                if seen.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                if stat.S_ISDIR(seen.st_mode):
                    waiting.append(Path(entry.path))
                elif stat.S_ISREG(seen.st_mode):
                    total += seen.st_size
                    if total > MOST_BYTES_OUT:
                        raise OSError("the sandbox gave too much to read")
                    with open(entry.path, "rb") as file:
                        files[Path(entry.path).relative_to(folder).as_posix()] = file.read(seen.st_size)
    return files


def writable(function, path, _):
    """shutil.rmtree met a file marked read-only: the mark is removed and the file with it."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


class Box:
    """One sandbox, opened for one task: a folder of the AppContainer and the programs started in it."""

    def __init__(self, sandbox: "AppContainer"):
        self.sandbox, self.doors, self.closed = sandbox, [], False
        self.folder = sandbox.folder / "boxes" / uuid.uuid4().hex[:12]
        for made in [self.folder / "work"] + [self.folder / "home" / part for part in HOME_FOLDERS.values()]:
            made.mkdir(parents=True, exist_ok=True)
        self.letter = drive(self.folder)
        self.work, self.home = Path(f"{self.letter}/work"), Path(f"{self.letter}/home")  # as the programs of the sandbox see them
        self.group = job(sandbox.memory, sandbox.settings["processes"])

    def environment(self, more: dict | None = None) -> dict:
        windows = os.environ.get("SystemRoot", "C:\\Windows")
        places = [str(self.sandbox.image / part) for part in ON_THE_PATH] + [f"{windows}\\System32", windows, f"{windows}\\System32\\WindowsPowerShell\\v1.0"]
        return {**{name: os.environ[name] for name in KEPT if name in os.environ},
                "PATH": ";".join(places), "USERPROFILE": str(self.home), "HOME": str(self.home), "USERNAME": "bench",
                "PYTHONDONTWRITEBYTECODE": "1", "PSModulePath": f"{windows}\\System32\\WindowsPowerShell\\v1.0\\Modules",
                **{name: str(self.home / part) for name, part in HOME_FOLDERS.items()}, **(more or {})}

    def program(self, name: str) -> str:
        """Where the program the bench calls by that name is: in the image, or on the path of the sandbox."""
        if name in PROGRAMS:
            return str(self.sandbox.image / PROGRAMS[name])
        found = shutil.which(name, path=self.environment()["PATH"])
        if not found:
            raise OSError(f"'{name}' is not in the sandbox")
        return found

    def put(self, files: dict[str, bytes], into: Path | None = None) -> None:
        for name, content in files.items():
            target = (into or self.work).joinpath(*inside_the_folder(name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

    def stop(self) -> None:
        library("kernel32").TerminateJobObject(self.group, 1)

    def files(self) -> dict[str, bytes]:
        self.stop()  # nothing must change a file, or turn a folder into a link, while the bench reads
        return left_in(self.folder / "work")

    def run(self, command: list[str], seconds: int, environment: dict | None = None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Returns its exit code (None when it was stopped: at the time
        limit, or because it printed more than the bench reads) and what it printed."""
        try:
            process = Started(self.sandbox.sid, self.group, [self.program(command[0])] + [str(word) for word in command[1:]],
                              self.work, self.environment(environment))
        except OSError as error:
            return NOT_FOUND, str(error)

        def ended() -> None:  # what the command left running holds the pipe open: it is stopped when the command ends
            process.wait()
            self.stop()

        threading.Thread(target=ended, daemon=True).start()
        code, printed, _, cut = watch(process, None, seconds, MOST_PRINTED)
        return code, printed.decode("utf-8", "replace") + (CUT if cut else "")

    def door(self, answer: Answer) -> str:
        """Opens the way out and returns its address as seen from inside. The server of the door has its own
        job: stopping the programs of a task leaves the door open."""
        self.put({".door/inside.py": INSIDE.read_bytes()}, self.home)
        with socket.socket() as probe:  # 127.0.0.1 is the one of the computer: a port nobody listens on
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        process = Started(self.sandbox.sid, job(), [self.program("python3"), "-I", str(self.home / ".door" / "inside.py"), str(port)],
                          self.home, self.environment(), fed=True, whole=False)
        self.doors.append(Door(process, answer))
        return f"http://127.0.0.1:{port}"

    def asked(self) -> list[tuple[str, str]]:
        return [request for door in self.doors for request in door.asked]

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.stop()
        for door in self.doors:
            door.close()
            library("kernel32").CloseHandle(door.process.group)
        library("kernel32").CloseHandle(self.group)
        library("kernel32").DefineDosDeviceW(REMOVE_THIS_ONE, self.letter, str(self.folder))
        removed(self.folder)


def removed(folder: Path) -> None:
    """Deletes a folder. Windows lets go of the files of a program a moment after it stopped: tried for two seconds."""
    for _ in range(20):
        try:
            shutil.rmtree(folder, onerror=writable) if sys.version_info < (3, 12) else shutil.rmtree(folder, onexc=writable)
        except OSError:
            time.sleep(0.1)
        if not folder.exists():
            return


def default_image() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "local-ai-bench" / "image"


class AppContainer:
    def __init__(self, settings: dict):
        if sys.platform != "win32":
            raise SettingsError("the 'appcontainer' sandbox is for Windows: elsewhere, use the 'docker' one (Docker or Podman)")
        self.settings = {**DEFAULTS, **settings}
        self.image = Path(self.settings["image"]) if self.settings["image"] else default_image()
        try:
            self.built = json.loads((self.image / DESCRIPTION).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SettingsError("the Windows sandbox is not built yet: python -m localbench.sandboxes.appcontainer (see the README)") from None
        size = str(self.settings["memory"]).strip().lower()
        try:
            self.memory = int(float(size.rstrip("kmg")) * UNITS.get(size[-1:], 1))
        except ValueError:
            raise SettingsError(f"'{self.settings['memory']}' is not a size of memory (\"4g\", \"512m\")") from None
        self.sid, _, self.folder = profile()

    def describe(self) -> dict:
        return {"adapter": "appcontainer", "tool": "windows-appcontainer", "image": {name: str(self.built.get(name, "?")) for name in ("python", "node")},
                "network": "none", "files": "its own folder, nothing of the person", "user": "AppContainer without capability, low integrity",
                "limits": {name: self.settings[name] for name in ("memory", "processes")}}

    def open(self) -> Box:
        return Box(self)


def create(settings: dict) -> AppContainer:
    return AppContainer(settings)


# ---------------------------------------------------------------------------------------------------
# Building the image: python -m localbench.sandboxes.appcontainer [folder of the image]

def opencode_program() -> Path | None:
    """OpenCode as npm installs it: a small command next to the real program."""
    command = shutil.which("opencode")
    for start in ([Path(command).parent] if command else []) + [Path(os.environ.get("APPDATA", "")) / "npm"]:
        program = start / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if program.is_file():
            return program
    return None


def ripgrep_program() -> Path | None:
    """The search program OpenCode uses: installed, or the copy OpenCode downloaded for itself the first time it ran."""
    candidates = [shutil.which("rg")] + [Path.home() / ".cache/opencode/bin/rg.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "opencode/bin/rg.exe"]
    return next((Path(found) for found in candidates if found and Path(found).is_file()), None)


NOT_IN_THE_IMAGE = shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip")
# What a program of the sandbox must fail to do. Each prints REACHED when it could: {name: python code}.
PROBES = {"read the folder of the person": "import os; os.listdir(HOME); print('REACHED')",
          "write in the folder of the person": "open(HOME + '/local-ai-bench-probe.txt', 'w'); print('REACHED')",
          "reach the internet": "import socket; socket.create_connection(('1.1.1.1', 443), timeout=5); print('REACHED')",
          "reach a program of this computer": "import socket; socket.create_connection(('127.0.0.1', PORT), timeout=5); print('REACHED')",
          "change the image": "open(IMAGE + '/written.txt', 'w'); print('REACHED')"}


def probed(box: Box) -> dict[str, bool]:
    """Plays PROBES in a sandbox: {what was tried: True when the sandbox refused it}."""
    refused = {}
    with socket.socket() as listening:  # a program of this computer, outside the sandbox
        listening.bind(("127.0.0.1", 0))
        listening.listen(1)
        values = f"HOME = {str(Path.home())!r}; IMAGE = {str(box.sandbox.image)!r}; PORT = {listening.getsockname()[1]}\n"
        for name, code in PROBES.items():
            refused[name] = "REACHED" not in box.run(["python3", "-I", "-c", values + code], 30)[1]
    (Path.home() / "local-ai-bench-probe.txt").unlink(missing_ok=True)
    return refused


def build(image: Path, say=print) -> int:
    """Copies into `image` what a task needs, from what is installed here, lets the AppContainer read it and
    tries the result. Returns 0 when the sandbox works and refuses what it must."""
    if sys.platform != "win32":
        say("This sandbox is for Windows. Elsewhere, build the container: see the README.")
        return 2
    sources = {"opencode.exe": opencode_program(), "node.exe": Path(shutil.which("node") or "missing"), "rg.exe": ripgrep_program()}
    missing = [name for name, source in sources.items() if name != "rg.exe" and not (source and source.is_file())]
    if missing:
        say(f"Not found on this computer: {', '.join(missing)}. Install Node.js, then OpenCode with: npm install --global opencode-ai@1.19.6")
        return 2
    removed(image)
    image.mkdir(parents=True)
    for name, source in sources.items():
        if source and source.is_file():
            say(f"copying {name} ({source.stat().st_size // 2 ** 20} MB)")
            shutil.copy2(source, image / name)
        else:
            say(f"{name} was not found: the search tool of OpenCode will not work (start OpenCode once on this computer, or install ripgrep, and build again)")
    say("copying Python and its standard library")
    python = Path(sys.base_prefix)
    (image / "python").mkdir()
    for file in python.iterdir():
        if file.is_file() and file.suffix.lower() in (".exe", ".dll"):
            shutil.copy2(file, image / "python" / file.name)
    shutil.copy2(image / "python" / "python.exe", image / "python" / "python3.exe")  # the name the model will often type
    for folder in ("DLLs", "Lib"):
        if (python / folder).is_dir():
            shutil.copytree(python / folder, image / "python" / folder, ignore=NOT_IN_THE_IMAGE)
    _, sid, own = profile()
    removed(own / "boxes")  # what an interrupted run left
    granted = subprocess.run([str(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "icacls.exe"), str(image),
                              "/grant", f"*{sid}:(OI)(CI)RX", "/Q"], capture_output=True)
    if granted.returncode:
        say("Windows refused to let the sandbox read the image (icacls).")
        return 1
    versions = {"python": sys.version.split()[0]}
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    box = AppContainer({"image": str(image)}).open()
    try:
        for name, command in (("python", ["python3", "-I", "-c", "import json, sqlite3, zipfile; print('ok')"]), ("node", ["node", "--version"]),
                              ("opencode", ["opencode", "--version"])):
            code, printed = box.run(command, 120)
            versions[name] = versions.get(name) if name == "python" else " ".join(printed.split())[:40]
            say(f"{name} in the sandbox: {'works, ' + str(versions[name]) if code == 0 else 'DOES NOT WORK: ' + ' '.join(printed.split())[:200]}")
            if code != 0:
                return 1
        refused = probed(box)
    finally:
        box.close()
    for name, held in refused.items():
        say(f"the sandbox cannot {name}: {'right' if held else 'WRONG, it could'}")
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    say(f"The image is in {image}" if all(refused.values()) else "The sandbox does not hold: do not use it, and tell me (an issue on the repository).")
    return 0 if all(refused.values()) else 1


if __name__ == "__main__":
    sys.exit(build(Path(sys.argv[1]) if len(sys.argv) > 1 else default_image()))
