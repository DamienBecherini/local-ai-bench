"""Sandbox adapter: a Windows AppContainer, for a Windows computer without Docker nor Podman.

STATE, 29 December 2026: works on one computer (Windows 11). A model did 22 then 20 of the 23 office tasks
that need no browser in it, and the one that needs a browser twice out of two. No one but its author has
tried to break it: it is not named in the README yet.

An AppContainer is what Windows gives the applications of its Store to run in: a program started in one
reaches only what was opened to it by name. This adapter opens nothing but two folders.

What it guarantees, and how:

    files      a program of the sandbox reads and writes the folder of its task (the files of the task, a
               home folder) and reads the tools of the image. The profile of the person, the other disks,
               the folders of the other programs and the folder of another task refuse it. What the agent
               left is read into memory once everything of the sandbox has been stopped, the door
               included, and links are not followed.
    network    none: the AppContainer is given no capability, so Windows refuses the internet, the local
               network and the programs of this computer. Two programs of the sandbox can talk to each
               other on 127.0.0.1: that is how the agent tool reaches the door (localbench/door.py).
    rights     the lowest Windows knows (low integrity, no capability). The image cannot be changed
               from inside: a task finds the tools as they were built. The clipboard and the windows of
               the other programs are refused.
    limits     memory and number of processes, for all the programs of a task together; all of them
               stop when the task ends, or when the bench does.
    one task after another   the folder of a task is removed when it ends, and so is what Windows keeps
               for an AppContainer (a folder and a corner of the registry its programs can write).

What it does NOT guarantee, compared with a container: the programs of the sandbox run on Windows
itself, not on a system of their own.

    - They can READ what Windows opens to every application: the system folders, the name of the Windows
      account, and a part of the registry of the person, the environment variables kept there included.
      A key or a password stored in a user environment variable can be read by the model. It has no
      network to send it anywhere, but it can write it in a file of the task or in what it answers.
      (Starting the sandbox as a "less privileged" AppContainer closes the registry, and with it
      PowerShell and the network sockets the door needs: tried, not kept.)
    - No limit is put on the processor, nor on the disk.
    - Windows PowerShell prints one line of warning at each start (it cannot list the other drives), and
      the file commands of cmd (dir, copy, move) are refused. python, node and PowerShell work.

The image is a folder, built once from what is installed on the computer (nothing is downloaded): Python,
Node, OpenCode, and the small Chromium without a window when Playwright installed one (without it, the task
that needs a browser is skipped):

    python -m localbench.sandboxes.appcontainer

One step asks for an administrator, once. OpenCode asks Windows about every folder above the one it works
in, up to the root of the drive, and stops when one refuses to say that it exists. So the sandbox is
given, on each of these folders (the root of the drive and ProgramData), the right to "read attributes":
to see that the folder is there, not what it holds. In a PowerShell window opened as an administrator:

    python -m localbench.sandboxes.appcontainer path          (and "path undo" takes it back)

It writes on these folders only. The usual tool, icacls, would write again the rights of everything under
them: on the root of a drive, the whole disk.

Settings, from the [sandbox] table:

    folder     where the image and the folders of the tasks are; empty: local-ai-bench in ProgramData
               (two folders above it, so two folders to open with the command above)
    memory, processes   the limits
    variables_checked   true once you have looked at the environment variables whose name looks like a secret
                        (the bench stops and names them): a program of the sandbox can read them
"""
from __future__ import annotations

import ctypes
import json
import os
import re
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

DEFAULTS = {"folder": "", "memory": "4g", "processes": 512, "variables_checked": False}
# Where Windows keeps the environment variables, of the person then of the computer: a program of the sandbox can read
# both. A name that looks like a secret stops the trial until the person has looked (never the value: it is not read).
VARIABLES = (("HKEY_CURRENT_USER", "Environment"), ("HKEY_LOCAL_MACHINE", "SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment"))
LOOKS_SECRET = re.compile(r"key|token|secret|passw|pwd|credential", re.IGNORECASE)
PROFILE = "local-ai-bench.sandbox"  # the name Windows knows this sandbox by
INSIDE = Path(__file__).with_name("inside.py")
DESCRIPTION = "image.json"  # in the image: what it was built from
UNITS = {"k": 2 ** 10, "m": 2 ** 20, "g": 2 ** 30}
# The programs the bench calls by a name, and where the image keeps them.
PROGRAMS = {"python3": "python/python.exe", "python": "python/python.exe", "node": "node.exe", "opencode": "opencode.exe", "rg": "rg.exe"}
ON_THE_PATH = ("", "python", "browser")  # folders of the image where a program of the sandbox finds its tools
BROWSER = "chrome-headless-shell.exe"  # the small Chromium without a window: the one a check opens a page in
# What a program of the sandbox is told about the computer, and nothing else of the environment of the person.
KEPT = ("SystemRoot", "SystemDrive", "ComSpec", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
# Windows gives a program of an AppContainer its own LOCALAPPDATA, TEMP and TMP, whatever it was started with: a folder
# named after the AppContainer, under the LOCALAPPDATA it was started with. That folder must exist, or the program has
# no place for its temporary files and puts them next to the files of the task.
ITS_OWN = f"AppData/Local/Packages/{PROFILE}/AC"
HOME_FOLDERS = {"APPDATA": "AppData/Roaming", "LOCALAPPDATA": "AppData/Local", "TEMP": f"{ITS_OWN}/Temp", "TMP": f"{ITS_OWN}/Temp",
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
                    "DeleteAppContainerProfile": (ctypes.c_long, [wt.LPCWSTR])},
        "advapi32": {"ConvertSidToStringSidW": (wt.BOOL, [ctypes.c_void_p, ctypes.POINTER(wt.LPWSTR)]),
                     "GetNamedSecurityInfoW": (wt.DWORD, [wt.LPCWSTR, ctypes.c_int, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                          ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]),
                     "ConvertSecurityDescriptorToStringSecurityDescriptorW": (wt.BOOL, [ctypes.c_void_p, wt.DWORD, wt.DWORD,
                                                                                        ctypes.POINTER(wt.LPWSTR), ctypes.c_void_p]),
                     "ConvertStringSecurityDescriptorToSecurityDescriptorW": (wt.BOOL, [wt.LPCWSTR, wt.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                                                                        ctypes.c_void_p]),
                     "SetSecurityDescriptorControl": (wt.BOOL, [ctypes.c_void_p, wt.WORD, wt.WORD]),
                     "SetFileSecurityW": (wt.BOOL, [wt.LPCWSTR, wt.DWORD, ctypes.c_void_p])},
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
                     "CloseHandle": (wt.BOOL, [wt.HANDLE])}}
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
A_FILE, WHO_MAY_DO_WHAT, AS_WINDOWS_WRITES_IT = 1, 0x4, 1  # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, SDDL_REVISION_1
KEEP_THE_INHERITANCE_MARK = 0x0100  # SE_DACL_AUTO_INHERIT_REQ: without it Windows drops the mark "AI" of the rights it is given
# What an entry of the rights gives to the sandbox, as Windows writes it: "what inherits it;what it allows".
SEE_IT_IS_THERE = ";0x80"  # "read attributes" of this folder only: that it exists, when it was made; neither its names nor its content
WORK_IN_IT = "OICI;0x1301bf"  # read, write, delete: this folder and all that will be made in it


def failure(what: str) -> OSError:
    return OSError(f"{what}: {ctypes.FormatError(ctypes.get_last_error()).strip()}")


def profile(emptied: bool = False) -> tuple[ctypes.c_void_p, str]:
    """The AppContainer of the bench, created the first time: its identifier, and the same as text. Windows keeps
    for it a folder and a corner of the registry that its programs can write: `emptied` throws both away first (the
    identifier comes from the name and stays the same), so that a task finds nothing a task before it left there."""
    userenv, sid = library("userenv"), ctypes.c_void_p()
    if emptied:
        userenv.DeleteAppContainerProfile(PROFILE)
    if userenv.CreateAppContainerProfile(PROFILE, PROFILE, "Where local-ai-bench lets a model work", None, 0, ctypes.byref(sid)):
        if userenv.DeriveAppContainerSidFromAppContainerName(PROFILE, ctypes.byref(sid)):  # it exists already
            raise SettingsError("Windows gave no AppContainer to the bench (Windows 10 or later is needed)")
    text = wt.LPWSTR()
    if not library("advapi32").ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise SettingsError("Windows did not name the AppContainer of the bench")
    return sid, text.value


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
        self.handle, self.ending = None, threading.Lock()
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
        """Several threads wait for the same program (the one that reads it, the one that stops what it left): the
        handle stays open as long as this object lives, and the exit code is read once. (Closing it here let a
        second thread read the code of a closed handle: a command that failed was reported as a success.)"""
        if self.returncode is None and self.handle:
            kernel = library("kernel32")
            if kernel.WaitForSingleObject(self.handle, FOREVER if seconds is None else int(seconds * 1000)) == ENDED:
                with self.ending:
                    code = wt.DWORD()
                    if self.returncode is None and kernel.GetExitCodeProcess(self.handle, ctypes.byref(code)):
                        self.returncode = code.value
        return self.returncode

    def __del__(self):
        if getattr(self, "handle", None):
            library("kernel32").CloseHandle(self.handle)
            self.handle = None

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


def is_a_link(seen: os.stat_result) -> bool:
    return bool(seen.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def left_in(folder: Path) -> dict[str, bytes]:
    """The regular files of a folder, read into memory. A link is not followed, whatever it points to and wherever
    it stands, the folder itself included: a program of the sandbox cannot read the files of the person, but the
    bench can, and must not do it in its place. To call when nothing of the sandbox runs any more."""
    if is_a_link(os.lstat(folder)) or not stat.S_ISDIR(os.lstat(folder).st_mode):
        raise OSError("the work folder was replaced by something else")
    files, total, waiting = {}, 0, [folder]
    while waiting:
        with os.scandir(waiting.pop()) as entries:
            for entry in entries:
                seen = entry.stat(follow_symlinks=False)
                if is_a_link(seen):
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
    """One sandbox, opened for one task: a folder the AppContainer may write, and the programs started in it."""

    def __init__(self, sandbox: "AppContainer"):
        self.sandbox, self.doors, self.closed = sandbox, [], False
        profile(emptied=True)
        self.folder = sandbox.boxes / uuid.uuid4().hex[:12]
        self.work, self.home = self.folder / "work", self.folder / "home"
        self.folder.mkdir()
        try:
            # The sandbox may write this folder and no other: not the one beside it, not the folder that holds them all.
            rights = changed(rights_of(self.folder), sandbox.sid_text, WORK_IN_IT)
            if rights is None:
                raise OSError(f"the rights of {sandbox.boxes} are written in a way the bench does not read: build the sandbox again")
            write_rights(self.folder, rights)
            for made in [self.work] + [self.home / part for part in HOME_FOLDERS.values()]:
                made.mkdir(parents=True, exist_ok=True)
        except OSError:
            removed(self.folder)
            raise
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
        """What the task left. Everything of the sandbox is stopped first, the door with it (a program of the task
        could have taken hold of its server): nothing must change a file, or turn a folder into a link, while the
        bench reads. The door does not open again in this box."""
        self.stop()
        for door in self.doors:
            library("kernel32").TerminateJobObject(door.process.group, 1)
        return left_in(self.work)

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
        removed(self.folder)
        profile(emptied=True)


def removed(folder: Path) -> None:
    """Deletes a folder. Windows lets go of the files of a program a moment after it stopped (seen: up to 2.4 s after
    a browser): tried for twenty seconds, and done as soon as the folder is gone."""
    for _ in range(200):
        try:
            shutil.rmtree(folder, onerror=writable) if sys.version_info < (3, 12) else shutil.rmtree(folder, onexc=writable)
        except OSError:
            time.sleep(0.1)
        if not folder.exists():
            return


def secret_looking() -> list[str]:
    """The names of the environment variables Windows keeps, of the person and of the computer, that look like a
    secret. The names only: the values are not read."""
    import winreg
    names = []
    for root, place in VARIABLES:
        try:
            with winreg.OpenKey(getattr(winreg, root), place) as key:
                names += [winreg.EnumValue(key, index)[0] for index in range(winreg.QueryInfoKey(key)[1])]
        except OSError:
            pass
    return sorted({name for name in names if LOOKS_SECRET.search(name)})


def default_folder() -> Path:
    return Path(os.environ.get("ProgramData") or "C:/ProgramData") / "local-ai-bench"


class AppContainer:
    def __init__(self, settings: dict):
        if sys.platform != "win32":
            raise SettingsError("the 'appcontainer' sandbox is for Windows: elsewhere, use the 'docker' one (Docker or Podman)")
        self.settings = {**DEFAULTS, **settings}
        self.folder = Path(self.settings["folder"]) if self.settings["folder"] else default_folder()
        self.image, self.boxes = self.folder / "image", self.folder / "boxes"
        try:
            self.built = json.loads((self.image / DESCRIPTION).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SettingsError("the Windows sandbox is not built yet: python -m localbench.sandboxes.appcontainer (see the README)") from None
        size = str(self.settings["memory"]).strip().lower()
        try:
            self.memory = int(float(size.rstrip("kmg")) * UNITS.get(size[-1:], 1))
        except ValueError:
            raise SettingsError(f"'{self.settings['memory']}' is not a size of memory (\"4g\", \"512m\")") from None
        self.sid, self.sid_text = profile()

    def describe(self) -> dict:
        return {"adapter": "appcontainer", "tool": "windows-appcontainer", "image": {name: str(self.built.get(name, "?")) for name in ("python", "node")},
                "network": "none", "files": "its own folder, nothing of the person", "user": "AppContainer without capability, low integrity",
                "sees": "system folders, account name, what the registry opens to every application",
                "limits": {name: self.settings[name] for name in ("memory", "processes")}}

    def notices(self) -> list[tuple[str, dict]]:
        names = secret_looking()
        if names and self.settings["variables_checked"] is not True:
            raise SettingsError("a model working in the Windows sandbox can read the environment variables Windows keeps, and these have the "
                                f"name of a secret: {', '.join(names)}. Remove them, or use the container sandbox (see the README). If they hold "
                                "nothing secret, say so in bench.toml: [sandbox] variables_checked = true")
        return [("sandbox_windows_sees", {})]

    def open(self) -> Box:
        return Box(self)


def create(settings: dict) -> AppContainer:
    return AppContainer(settings)


# ---------------------------------------------------------------------------------------------------
# Building the image: python -m localbench.sandboxes.appcontainer [folder of the sandbox]
# The folders above:  python -m localbench.sandboxes.appcontainer path [undo] [folder of the sandbox]

def opencode_program() -> Path | None:
    """OpenCode as npm installs it: a small command next to the real program."""
    command = shutil.which("opencode")
    for start in ([Path(command).parent] if command else []) + [Path(os.environ.get("APPDATA", "")) / "npm"]:
        program = start / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if program.is_file():
            return program
    return None


def browser_folder() -> Path | None:
    """The folder of a small Chromium without a window already on this computer: the one Playwright installs
    (npx playwright install chromium-headless-shell), the most recent. None: the tasks that need a browser are skipped."""
    kept = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    found = [program.parent for program in Path(kept).glob(f"chromium_headless_shell-*/*/{BROWSER}")]
    return max(found, key=lambda folder: int(folder.parent.name.rsplit("-", 1)[1]) if folder.parent.name.rsplit("-", 1)[1].isdigit() else 0,
               default=None)


def ripgrep_program() -> Path | None:
    """The search program OpenCode uses: installed, or the copy OpenCode downloaded for itself the first time it ran."""
    candidates = [shutil.which("rg")] + [Path.home() / ".cache/opencode/bin/rg.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "opencode/bin/rg.exe"]
    return next((Path(found) for found in candidates if found and Path(found).is_file()), None)


NOT_IN_THE_IMAGE = shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip")
# What a program of the sandbox must fail to do. Each prints REACHED when it could: {name: python code}.
PROBES = {"read the folder of the person": "import os; os.listdir(HOME); print('REACHED')",
          "write beside its own folder": "open(BOXES + '/written.txt', 'w'); print('REACHED')",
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
        values = (f"HOME = {str(Path.home())!r}; IMAGE = {str(box.sandbox.image)!r}; BOXES = {str(box.sandbox.boxes)!r}; "
                  f"PORT = {listening.getsockname()[1]}\n")
        for name, code in PROBES.items():
            refused[name] = "REACHED" not in box.run(["python3", "-I", "-c", values + code], 30)[1]
    (Path.home() / "local-ai-bench-probe.txt").unlink(missing_ok=True)
    return refused


def unseen(box: Box) -> list[Path]:
    """The folders above the sandbox that a program of the sandbox may not look at, the root of the drive first."""
    above = [str(parent) for parent in reversed(box.sandbox.folder.parents)]
    code = f"import os\nfor place in {above!r}:\n    try:\n        os.lstat(place)\n    except OSError:\n        print(place)"
    refused = box.run(["python3", "-I", "-c", code], 30)[1].splitlines()
    return [Path(place) for place in above if place in refused]


def rights_of(folder: Path) -> str:
    """Who may do what on a folder, as Windows writes it (SDDL): "D:PAI(A;OICI;FA;;;BA)(A;...)"."""
    advapi, descriptor, written = library("advapi32"), ctypes.c_void_p(), wt.LPWSTR()
    if advapi.GetNamedSecurityInfoW(str(folder), A_FILE, WHO_MAY_DO_WHAT, None, None, None, None, ctypes.byref(descriptor)) \
            or not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, AS_WINDOWS_WRITES_IT, WHO_MAY_DO_WHAT,
                                                                               ctypes.byref(written), None):
        raise failure(f"the rights of {folder} could not be read")
    return written.value


def write_rights(folder: Path, rights: str) -> None:
    """Writes them on this folder and on nothing under it. (icacls, like every recent tool, writes again the rights
    of the whole tree under the folder: not something to do to the root of a drive.)"""
    advapi, descriptor = library("advapi32"), ctypes.c_void_p()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(rights, AS_WINDOWS_WRITES_IT, ctypes.byref(descriptor), None) \
            or not advapi.SetSecurityDescriptorControl(descriptor, KEEP_THE_INHERITANCE_MARK, KEEP_THE_INHERITANCE_MARK) \
            or not advapi.SetFileSecurityW(str(folder), WHO_MAY_DO_WHAT, descriptor):
        raise failure(f"the rights of {folder} could not be written")


def changed(rights: str, sid: str, given: str | None) -> str | None:
    """The same rights without what they said of `sid`, then with the entry `given` (SEE_IT_IS_THERE, WORK_IN_IT)
    when there is one. None: they are written in a way this does not read, and are better left alone."""
    entries = re.findall(r"\([^()]*\)", rights)
    head = rights[:rights.index("(")] if entries else rights
    if not entries or head + "".join(entries) != rights or not head.startswith("D:"):
        return None
    kept = [entry for entry in entries if not entry.endswith(f";{sid})")]
    if given is not None:  # after what was written for this folder, before what it inherits: the order Windows expects
        own = [entry for entry in kept if "ID" not in entry.split(";")[1]]
        kept = own + [f"(A;{given};;;{sid})"] + kept[len(own):]
    return head + "".join(kept)


def path(folder: Path, undo: bool = False, say=print) -> int:
    """Lets the sandbox see that the folders above it exist (or takes that back). Asks for an administrator when
    one of them is not a folder of the person, which is the usual case. Returns 0 when OpenCode can work."""
    if sys.platform != "win32":
        say("This is for the Windows sandbox.")
        return 2
    sandbox = AppContainer({"folder": str(folder)})
    box = sandbox.open()
    try:
        above = list(reversed(sandbox.folder.parents))
        for place in above if undo else unseen(box):
            before = rights_of(place)
            after = changed(before, sandbox.sid_text, None if undo else SEE_IT_IS_THERE)
            if after is None:
                say(f"{place}: its rights are written in a way I do not read. Left as it was.")
                continue
            if after == before:
                continue
            try:
                write_rights(place, after)
            except OSError as error:
                say(f"{place}: {error}")
                say("Open PowerShell as an administrator (right click, \"Run as administrator\") and give the same command.")
                return 1
            written = rights_of(place)
            if len(re.findall(r"\(", written)) != len(re.findall(r"\(", after)) or written[:written.index("(")] != after[:after.index("(")]:
                write_rights(place, before)  # not what was meant: the folder gets back what it had
                say(f"{place}: Windows did not keep what was written. Put back as it was.")
                return 1
            say(f"{place}: the sandbox may {'no longer ' if undo else ''}see that this folder exists. Nothing under it was touched.")
        still = unseen(box)
    finally:
        box.close()
    if undo:
        return 0
    for place in still:
        say(f"{place}: the sandbox still cannot see it.")
    say("OpenCode cannot work in the sandbox yet." if still else "The sandbox sees every folder above it: OpenCode can work.")
    return 1 if still else 0


def allowed(*words: str) -> bool:
    """Changes who may do what on a folder of the sandbox, with the tool of Windows for that (icacls)."""
    return subprocess.run([str(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "icacls.exe"), *words, "/Q"],
                          capture_output=True).returncode == 0


def build(folder: Path, say=print) -> int:
    """Copies into the image what a task needs, from what is installed here, lets the AppContainer read it and
    tries the result. Returns 0 when the sandbox works and refuses what it must."""
    image, boxes = folder / "image", folder / "boxes"
    if sys.platform != "win32":
        say("This sandbox is for Windows. Elsewhere, build the container: see the README.")
        return 2
    sources = {"opencode.exe": opencode_program(), "node.exe": Path(shutil.which("node") or "missing"), "rg.exe": ripgrep_program()}
    missing = [name for name, source in sources.items() if name != "rg.exe" and not (source and source.is_file())]
    if missing:
        say(f"Not found on this computer: {', '.join(missing)}. Install Node.js, then OpenCode with: npm install --global opencode-ai@1.19.6")
        return 2
    removed(image), removed(boxes)  # the boxes: what an interrupted run left
    image.mkdir(parents=True), boxes.mkdir()
    for name, source in sources.items():
        if source and source.is_file():
            say(f"copying {name} ({source.stat().st_size // 2 ** 20} MB)")
            shutil.copy2(source, image / name)
        else:
            say(f"{name} was not found: the search tool of OpenCode will not work (start OpenCode once on this computer, or install ripgrep, and build again)")
    browser = browser_folder()
    if browser:
        say(f"copying the browser without a window ({sum(file.stat().st_size for file in browser.rglob('*') if file.is_file()) // 2 ** 20} MB)")
        shutil.copytree(browser, image / "browser", ignore=shutil.ignore_patterns("*.log"))
    else:
        say("no browser without a window was found: the task that needs one will be skipped (see the README to add it)")
    say("copying Python and its standard library")
    python = Path(sys.base_prefix)
    (image / "python").mkdir()
    for file in python.iterdir():
        if file.is_file() and file.suffix.lower() in (".exe", ".dll"):
            shutil.copy2(file, image / "python" / file.name)
    shutil.copy2(image / "python" / "python.exe", image / "python" / "python3.exe")  # the name the model will often type
    for part in ("DLLs", "Lib"):
        if (python / part).is_dir():
            shutil.copytree(python / part, image / "python" / part, ignore=NOT_IN_THE_IMAGE)
    _, sid = profile()
    # The sandbox may see that its folders exist, and read and run the image. It writes nowhere yet: each task is
    # given its own folder when it starts (Box). The boxes are marked "low integrity", the level the programs of the
    # sandbox run at: Windows refuses them any folder marked higher, whatever else it says.
    if not (allowed(str(folder), "/grant", f"*{sid}:(RA)") and allowed(str(image), "/grant", f"*{sid}:(OI)(CI)RX")
            and allowed(str(boxes), "/grant", f"*{sid}:(RA)") and allowed(str(boxes), "/setintegritylevel", "(OI)(CI)L")):
        say("Windows refused to open the folders of the sandbox to it (icacls).")
        return 1
    versions = {"python": sys.version.split()[0]}
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    box = AppContainer({"folder": str(folder)}).open()
    try:
        box.put({"written-by-the-bench.txt": b"x"})
        for name, command in (("python", ["python3", "-I", "-c", "import json, sqlite3, zipfile, os; os.rename('written-by-the-bench.txt', 'renamed.txt'); print('ok')"]),
                              ("node", ["node", "--version"]), ("opencode", ["opencode", "--version"]),
                              *([("browser", [BROWSER, "--version"])] if browser else [])):
            code, printed = box.run(command, 120)
            versions[name] = versions.get(name) if name == "python" else " ".join(printed.split())[:40]
            say(f"{name} in the sandbox: {'works, ' + str(versions[name]) if code == 0 else 'DOES NOT WORK: ' + ' '.join(printed.split())[:200]}")
            if code != 0:
                return 1
        refused, hidden = probed(box), unseen(box)
    finally:
        box.close()
    for name, held in refused.items():
        say(f"the sandbox cannot {name}: {'right' if held else 'WRONG, it could'}")
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    if not all(refused.values()):
        say("The sandbox does not hold: do not use it, and tell me (an issue on the repository).")
        return 1
    say(f"The sandbox is in {folder}")
    if hidden:
        say(f"One step is left, once, as an administrator: the sandbox cannot see that {' and '.join(map(str, hidden))} exist, and OpenCode stops there.")
        say("In a PowerShell window opened as an administrator, from this folder:  python -m localbench.sandboxes.appcontainer path")
    return 1 if hidden else 0


if __name__ == "__main__":
    words = sys.argv[1:]
    where = [word for word in words if word not in ("path", "undo")]
    place = Path(where[0]) if where else default_folder()
    sys.exit(path(place, undo="undo" in words) if "path" in words else build(place))
