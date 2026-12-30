"""Sandbox adapter: a Windows AppContainer, for a Windows computer without Docker nor Podman.

STATE, 29 December 2026: works on one computer (Windows 11, a recent build). A model did 62 of 72 office tasks
in it, each of the 24 given three times (results/reference/more/office-windows-sandbox.json). Its code was read
once by a reviewer who did not write it, and what was found is corrected here; nobody has tried to break it
on a running computer, and it has never run on Windows 10.

An AppContainer is what Windows gives the applications of its Store to run in: a program started in one
reaches only what was opened to it by name. This adapter opens nothing but two folders.

What it guarantees, and how:

    files      a program of the sandbox reads and writes the folder of its task (the files of the task, a
               home folder) and reads the tools of the image. The profile of the person, the other disks
               that keep access rights (NTFS), the folders of the other programs, the shares of the network
               and those of WSL refuse it. What the agent left is read into memory once Windows counts no
               program of the sandbox any more, the door included, and links are not followed.
    network    none: the AppContainer is given no capability, so Windows refuses the internet, the local
               network and the programs of this computer. Two programs of the sandbox can talk to each
               other on 127.0.0.1: that is how the agent tool reaches the door (localbench/door.py).
    rights     the lowest Windows knows (low integrity, no capability). The image cannot be changed
               from inside: a task finds the tools as they were built. The clipboard and the windows of
               the other programs are refused. The folder of the sandbox is closed to the other accounts
               of the computer.
    limits     memory and number of processes, for all the programs of a task together, and others for
               the server of the door; all of them stop when the task ends, or when the bench does.
    one task after another   one box is open at a time (a second bench waits, then gives up). The folder of
               a task is removed when it ends, and so is what Windows keeps for an AppContainer (a folder
               and a corner of the registry its programs can write); what could not be removed is removed
               before the next task, or stops it.
    checked each time   what the sandbox must refuse is tried when it is built and again before each trial:
               the network is closed by Windows, and a setting of Windows could open it.

What it does NOT guarantee, compared with a container: the programs of the sandbox run on Windows
itself, not on a system of their own. A flaw of Windows is a way out.

    - They can READ what Windows opens to every application: the system folders, the name of the Windows
      account, and a part of the registry of the person: the environment variables, the names of the
      documents opened lately, the settings of Windows. A key or a password kept in an environment
      variable can be read by the model. A program of the sandbox cannot send it anywhere, but the model
      can repeat it in what it asks next: that goes through the door to the server of the model. With a
      model on this computer it stays here; with a model online it reaches that provider. The traces,
      when kept, hold it too. So the bench stops when a variable has the name of a secret (see
      "checked" below). (Starting the sandbox as a "less privileged" AppContainer closes the registry,
      and with it PowerShell and the network sockets the door needs: tried, not kept.)
    - A drive that keeps no access rights (FAT32, exFAT: USB sticks, memory cards) is probably open to
      them. The bench names such drives before a trial. Not tried.
    - Every task runs as the same AppContainer: the folder of a task that could not be removed is open
      to the next one, until the bench removes it.
    - No limit is put on the processor, nor on the disk.
    - A program Windows starts for them in another way (a service, a COM server) would not stop with the
      task. Not tried.
    - Windows PowerShell prints one line of warning at each start (it cannot list the other drives), and
      the file commands of cmd (dir, copy, move) are refused. python, node and PowerShell work.
    - WMI is refused, and some programs of Windows wait for it for ever instead of failing. The bench replaces
      the one OpenCode calls (taskkill, see taskkill.py); another one stops at the time limit of the command.

The image is a folder, built once from what is installed on the computer (nothing is downloaded): Python,
Node, OpenCode, and the small Chromium without a window when Playwright installed one (without it, the task
that needs a browser is skipped). The account that builds it is the one that uses it:

    python -m localbench.sandboxes.appcontainer

One step asks for an administrator, once. OpenCode asks Windows about every folder above the one it works
in, up to the root of the drive, and stops when one refuses to say that it exists. So the sandbox is
given, on each of these folders (the root of the drive and ProgramData), the right to "read attributes":
to see that the folder is there, not what it holds. In a PowerShell window opened as an administrator:

    python -m localbench.sandboxes.appcontainer path          (and "path undo" takes it back)

It writes on these folders only. The usual tool, icacls, would write again the rights of everything under
them: on the root of a drive, the whole disk.

When the bench stops because an environment variable has the name of a secret (KEY, TOKEN, PASSWORD...),
look at it. If it holds none, say so once; the names are kept, and the bench stops again only for a new one:

    python -m localbench.sandboxes.appcontainer checked

To take everything away (the rights on the folders above, the folder, what Windows keeps), as an administrator:

    python -m localbench.sandboxes.appcontainer remove

Settings, from the [sandbox] table:

    folder     where the image and the folders of the tasks are; empty: local-ai-bench in ProgramData
               (two folders above it, so two folders to open with the command above). Elsewhere, the
               commands above take it too: --folder
    memory, processes   the limits
    variables_checked   true: never stop for the name of an environment variable
"""
from __future__ import annotations

import argparse
import ctypes
import functools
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
OURS = "local-ai-bench-sandbox.txt"  # in the folder of the sandbox: the build made this folder, and may empty it
IN_USE = "in-use.lock"  # held while a box is open: one at a time, since all of them run as the same AppContainer
LOOKED_AT = "variables-looked-at.json"  # the names of variables the person said hold no secret
DOOR_MEMORY, DOOR_PROCESSES = 512 * 2 ** 20, 4  # the server of the door: one small program
EACH_FILE = 512  # what a file counts for besides its content, so that a million empty files are too much as well
# Where Windows keeps the environment variables, of the person then of the computer: a program of the sandbox can read
# both. A name that looks like a secret stops the trial until the person has looked (never the value: it is not read).
VARIABLES = (("HKEY_CURRENT_USER", "Environment"), ("HKEY_LOCAL_MACHINE", "SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment"))
LOOKS_SECRET = re.compile(r"key|token|secret|passw|pwd|credential", re.IGNORECASE)
PROFILE = "local-ai-bench.sandbox"  # the name Windows knows this sandbox by
INSIDE = Path(__file__).with_name("inside.py")
TASKKILL = Path(__file__).with_name("taskkill.py")  # in place of the one of Windows, which waits for ever in an AppContainer
TOOLS = ".tools"  # in the home folder of a box, first on its path: what replaces a program of Windows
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

    class ACCOUNTING(ctypes.Structure):
        _fields_ = [("Times", ctypes.c_int64 * 4), ("TotalPageFaultCount", wt.DWORD), ("TotalProcesses", wt.DWORD),
                    ("ActiveProcesses", wt.DWORD), ("TotalTerminatedProcesses", wt.DWORD)]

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
                     "SetFileSecurityW": (wt.BOOL, [wt.LPCWSTR, wt.DWORD, ctypes.c_void_p]),
                     "FreeSid": (ctypes.c_void_p, [ctypes.c_void_p])},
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
                     "QueryInformationJobObject": (wt.BOOL, [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p]),
                     "GetLogicalDrives": (wt.DWORD, []),
                     "GetDriveTypeW": (wt.UINT, [wt.LPCWSTR]),
                     "GetVolumeInformationW": (wt.BOOL, [wt.LPCWSTR, wt.LPWSTR, wt.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                         wt.LPWSTR, wt.DWORD]),
                     "LocalFree": (ctypes.c_void_p, [ctypes.c_void_p]),
                     "SetErrorMode": (wt.UINT, [wt.UINT]),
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
EXTENDED_LIMITS_CLASS, UI_RESTRICTIONS_CLASS, ACCOUNTING_CLASS = 9, 4, 1
EVERY_UI_RESTRICTION = 0xFF  # no clipboard, no window of another program, no change of the display, no shutdown
FOREVER, ENDED, NOT_RESUMED = 0xFFFFFFFF, 0, 0xFFFFFFFF
ALREADY_THERE, REFUSED, HELD_BY_ANOTHER = 0x800700B7, 5, 32  # what Windows answers: it exists; access denied; a program has it open
A_FILE, WHOSE_IT_IS, WHO_MAY_DO_WHAT, AS_WINDOWS_WRITES_IT = 1, 0x1, 0x4, 1  # SE_FILE_OBJECT, OWNER and DACL_SECURITY_INFORMATION, SDDL_REVISION_1
KEEP_THE_INHERITANCE_MARK = 0x0100  # SE_DACL_AUTO_INHERIT_REQ: without it Windows drops the mark "AI" of the rights it is given
# What an entry of the rights gives to the sandbox, as Windows writes it: "what inherits it;what it allows".
# "Read attributes" of this folder only: that it exists, when it was made; neither its names nor its content. With
# "synchronize" (to wait on what was opened), which gives nothing more but which Windows asks with every opening: without
# it only the newest Windows 11 answers, by a call that opens nothing.
SEE_IT_IS_THERE = ";0x100080"
OPENED_FOR_ME = "D:(A;OICI;FA;;;{me})"  # what a folder to delete is given when a program of the sandbox closed it to the person
WORK_IN_IT = "OICI;0x1301bf"  # read, write, delete: this folder and all that will be made in it


def failure(what: str) -> OSError:
    return OSError(f"{what}: {ctypes.FormatError(ctypes.get_last_error()).strip()}")


def profile() -> tuple[ctypes.c_void_p, str]:
    """The AppContainer of the bench, created the first time: its identifier, and the same as text."""
    userenv, sid, text = library("userenv"), ctypes.c_void_p(), wt.LPWSTR()
    answer = userenv.CreateAppContainerProfile(PROFILE, PROFILE, "Where local-ai-bench lets a model work", None, 0, ctypes.byref(sid)) & 0xFFFFFFFF
    if answer == ALREADY_THERE:
        answer = userenv.DeriveAppContainerSidFromAppContainerName(PROFILE, ctypes.byref(sid)) & 0xFFFFFFFF
    if answer:
        raise SettingsError(f"Windows gave no AppContainer to the bench (answer {answer:#010x}; Windows 10 or later is needed)")
    if not library("advapi32").ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise SettingsError("Windows did not name the AppContainer of the bench")
    name = text.value
    library("kernel32").LocalFree(ctypes.cast(text, ctypes.c_void_p))
    return sid, name


def emptied() -> None:
    """Throws away what Windows keeps for the AppContainer, a folder and a corner of the registry that its programs
    can write, so that a task finds nothing a task before it left there. The identifier comes from the name and stays
    the same. Raises OSError when Windows keeps them (a program of the sandbox still runs, for instance)."""
    for _ in range(50):
        answer = library("userenv").DeleteAppContainerProfile(PROFILE) & 0xFFFFFFFF  # 0 as well when there was none
        if not answer:
            break
        time.sleep(0.1)
    else:
        raise OSError(f"Windows did not empty what it keeps for the sandbox (answer {answer:#010x})")
    library("advapi32").FreeSid(profile()[0])


@functools.lru_cache(maxsize=None)
def me() -> str:
    """The identifier Windows gives the account the bench runs as."""
    listed = subprocess.run([str(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                            capture_output=True, text=True, errors="replace").stdout
    found = re.search(r"S-1-[0-9-]+", listed)
    if not found:
        raise OSError("Windows did not name the account the bench runs as (whoami)")
    return found.group()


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
        error = failure("the limits of the sandbox were refused")
        kernel.CloseHandle(handle)
        raise error
    return handle


def stopped(jobs: list, seconds: float = 10) -> bool:
    """Stops every program of these jobs, and waits until Windows counts none: asking a job to stop does not wait
    for it. False when programs are still there after `seconds`."""
    kernel, counted, until = library("kernel32"), ACCOUNTING(), time.monotonic() + seconds
    for handle in jobs:
        kernel.TerminateJobObject(handle, 1)
    for handle in jobs:
        while kernel.QueryInformationJobObject(handle, ACCOUNTING_CLASS, ctypes.byref(counted), ctypes.sizeof(counted), None) and counted.ActiveProcesses:
            if time.monotonic() > until:
                return False
            time.sleep(0.01)
    return True


class Started:
    """A program running in the AppContainer, seen as subprocess.Popen shows one: stdin (when `fed`), stdout
    (with the errors), kill(), poll(), wait(), returncode. kill() stops everything in its job with it, or calls
    `stops` when one is given (the box stops more than one job)."""

    def __init__(self, sid, group, command: list[str], folder: Path, environment: dict, fed: bool = False, stops=None):
        kernel = library("kernel32")
        self.group, self.stops, self.returncode, self.stderr = group, stops, None, None
        self.handle, self.ending, prepared = None, threading.Lock(), False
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
        block = ctypes.create_unicode_buffer("".join(f"{name}={value}\0" for name, value in sorted(environment.items(), key=lambda one: one[0].upper())) + "\0")
        try:
            # Only these two handles go to the program, whatever else the bench holds open at that moment.
            prepared = bool(kernel.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)))
            if not prepared \
                    or not kernel.UpdateProcThreadAttribute(attributes, 0, SECURITY_CAPABILITIES_ATTRIBUTE, ctypes.byref(capabilities),
                                                            ctypes.sizeof(capabilities), None, None) \
                    or not kernel.UpdateProcThreadAttribute(attributes, 0, HANDLE_LIST_ATTRIBUTE, handles, ctypes.sizeof(handles), None, None):
                raise failure("the program could not be prepared")
            if not kernel.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, True, STARTED_WITH,
                                         block, str(folder), ctypes.byref(start), ctypes.byref(made)):
                raise failure(f"'{PureWindowsPath(command[0]).name}' did not start in the sandbox")
            self.handle = made.hProcess
            # It has not run yet: it was started suspended, and runs only once it is with the others of the sandbox.
            if not kernel.AssignProcessToJobObject(group, made.hProcess) or kernel.ResumeThread(made.hThread) == NOT_RESUMED:
                error = failure("the program could not be put with the others of the sandbox")
                kernel.TerminateProcess(made.hProcess, 1)
                kernel.CloseHandle(made.hProcess), kernel.CloseHandle(made.hThread)
                self.handle = None
                raise error
            kernel.CloseHandle(made.hThread)
        except BaseException:
            for end in (reading, giving):
                if end is not None:
                    os.close(end)
            raise
        finally:
            if prepared:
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
        if self.stops:
            self.stops()
        elif self.handle:
            library("kernel32").TerminateJobObject(self.group, 1)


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


def as_it_is(place) -> str:
    """The same path, written so that Windows takes it as it is: longer than 260 characters, or with a name Windows
    keeps for itself (con, aux, a name that ends with a dot). A program of the sandbox can make such files."""
    whole = os.path.abspath(place)
    return whole if whole.startswith("\\\\") else "\\\\?\\" + whole


def content_of(place: str, most: int) -> bytes:
    """What a file holds, `most` bytes and one more at most. Windows lets go of the files of a program a moment after
    it stopped: a file still held is tried again for five seconds."""
    for last in [False] * 49 + [True]:
        try:
            with open(place, "rb") as file:
                return file.read(most + 1)
        except PermissionError as error:
            if error.winerror != HELD_BY_ANOTHER or last:
                raise
            time.sleep(0.1)
    return b""


def left_in(folder: Path) -> dict[str, bytes]:
    """The regular files of a folder, read into memory. A link is not followed, whatever it points to and wherever
    it stands, the folder itself included: a program of the sandbox cannot read the files of the person, but the
    bench can, and must not do it in its place. To call when nothing of the sandbox runs any more."""
    top = as_it_is(folder)
    if is_a_link(os.lstat(top)) or not stat.S_ISDIR(os.lstat(top).st_mode):
        raise OSError("the work folder was replaced by something else")
    files, total, waiting = {}, 0, [top]
    while waiting:
        with os.scandir(waiting.pop()) as entries:
            for entry in entries:
                seen = entry.stat(follow_symlinks=False)
                if is_a_link(seen):
                    continue
                if stat.S_ISDIR(seen.st_mode):
                    waiting.append(entry.path)
                elif stat.S_ISREG(seen.st_mode):  # its size is read from the file, not from the list of the folder
                    content = content_of(entry.path, MOST_BYTES_OUT - total)
                    total += len(content) + EACH_FILE
                    if total > MOST_BYTES_OUT:
                        raise OSError("the sandbox gave too much to read")
                    files[PureWindowsPath(entry.path[len(top) + 1:]).as_posix()] = content
    return files


def writable(function, place, problem):
    """shutil.rmtree was refused. A file marked read-only: the mark is removed. A file or a folder a program of the
    sandbox closed to everybody: the person owns what the sandbox makes, and opens it again. Then the same again."""
    error = problem[1] if isinstance(problem, tuple) else problem
    try:
        os.chmod(place, stat.S_IWRITE)
    except OSError:
        pass
    if getattr(error, "winerror", None) == REFUSED:
        try:
            write_rights(place, OPENED_FOR_ME.format(me=me()))
        except OSError:
            pass
    if function not in (os.rmdir, os.unlink):
        raise error  # a folder that could not be listed: removed() starts again, now that it can be
    function(place)


def alone(folder: Path, seconds: float | None = None) -> int:
    """Holds the sandbox for one box, and waits `seconds` for another bench to let go of it. Every box runs as the
    same AppContainer: two open at once could write in each other. What is returned is given to os.close()."""
    held, until = os.open(folder / IN_USE, os.O_RDWR | os.O_CREAT), time.monotonic() + (WAIT_FOR_ANOTHER if seconds is None else seconds)
    while True:
        try:
            msvcrt.locking(held, msvcrt.LK_NBLCK, 1)
            return held
        except OSError:
            if time.monotonic() > until:
                os.close(held)
                raise SettingsError("another bench works in the Windows sandbox, which takes one at a time: wait for it to end") from None
            time.sleep(0.2)


WAIT_FOR_ANOTHER = 30


class Box:
    """One sandbox, opened for one task: a folder the AppContainer may write, and the programs started in it."""

    def __init__(self, sandbox: "AppContainer"):
        self.sandbox, self.doors, self.groups, self.closed, self.group, self.lock = sandbox, [], [], False, None, None
        self.folder = sandbox.boxes / uuid.uuid4().hex[:12]
        self.work, self.home = self.folder / "work", self.folder / "home"
        try:
            self.lock = alone(sandbox.folder)
            for left in sandbox.boxes.iterdir():  # what an interrupted run left: this bench is alone here, it holds the lock
                if not removed(left):
                    raise OSError(f"{left} was left by an earlier run and cannot be removed")
            emptied()
            self.folder.mkdir()
            # The sandbox may write this folder and no other: not the folder that holds them all, nor the image.
            rights = changed(rights_of(self.folder), sandbox.sid_text, WORK_IN_IT)
            if rights is None:
                raise OSError(f"the rights of {sandbox.boxes} are written in a way the bench does not read: build the sandbox again")
            write_rights(self.folder, rights)
            for made in [self.work] + [self.home / part for part in HOME_FOLDERS.values()]:
                made.mkdir(parents=True, exist_ok=True)
            self.put({f"{TOOLS}/taskkill.py": TASKKILL.read_bytes(),
                      f"{TOOLS}/taskkill.cmd": f'@"{sandbox.image / PROGRAMS["python"]}" -I "%~dp0taskkill.py" %*\r\n'.encode("mbcs")}, self.home)
            self.group = job(sandbox.memory, sandbox.settings["processes"])
        except OSError as error:
            self.close()
            raise SettingsError(f"the Windows sandbox could not be opened: {error}") from None
        except SettingsError:
            self.close()
            raise

    def environment(self, more: dict | None = None) -> dict:
        windows = os.environ.get("SystemRoot", "C:\\Windows")
        places = [str(self.home / TOOLS)] + [str(self.sandbox.image / part) for part in ON_THE_PATH] \
            + [f"{windows}\\System32", windows, f"{windows}\\System32\\WindowsPowerShell\\v1.0"]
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
        base = into or self.work
        for name, content in files.items():
            parts = inside_the_folder(name).parts
            for depth in range(len(parts) + 1):  # a folder a task turned into a link would take the file somewhere else
                place = base.joinpath(*parts[:depth])
                if os.path.lexists(place) and is_a_link(os.lstat(place)):
                    raise OSError(f"'{name[:80]}' goes through a link")
            target = base.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

    def stop(self, doors: bool = False) -> bool:
        """Stops what the task started, and the doors with it when asked. True once Windows counts no program left."""
        return stopped(([self.group] if self.group else []) + (self.groups if doors else []))

    def files(self) -> dict[str, bytes]:
        """What the task left. Everything of the sandbox is stopped first, the door with it (a program of the task
        could have taken hold of its server): nothing must change a file, or turn a folder into a link, while the
        bench reads. The door does not open again in this box."""
        if not self.stop(doors=True):
            raise OSError("programs of the sandbox did not stop: what the task left is not read")
        if is_a_link(os.lstat(self.folder)):
            raise OSError("the folder of the task was replaced by something else")
        return left_in(self.work)

    def run(self, command: list[str], seconds: int, environment: dict | None = None, given_up=None) -> tuple[int | None, str]:
        """Runs a command in the work folder. Returns its exit code (None when it was stopped: at the time
        limit, because `given_up` said so, or because it printed too much) and what it printed. Raises OSError when Windows
        did not start it: that says nothing of the model."""
        try:
            program = self.program(command[0])
        except OSError as error:
            return NOT_FOUND, str(error)
        # Stopped by the bench, it takes the doors with it: a program of the task can hand its output to the server
        # of a door, which would keep the bench reading.
        process = Started(self.sandbox.sid, self.group, [program] + [str(word) for word in command[1:]], self.work,
                          self.environment(environment), stops=lambda: self.stop(doors=True))

        def ended() -> None:  # what the command left running holds the pipe open: it is stopped when the command ends
            process.wait()
            self.stop()

        tidying = threading.Thread(target=ended, daemon=True)
        tidying.start()
        code, printed, _, cut = watch(process, None, seconds, MOST_PRINTED, given_up)
        tidying.join()  # before the next command starts in the same job: it would be stopped with what this one left
        return code, printed.decode("utf-8", "replace") + (CUT if cut else "")

    def door(self, answer: Answer) -> str:
        """Opens the way out and returns its address as seen from inside. The server of the door has its own
        job, with its own limits: stopping the programs of a task leaves the door open."""
        self.put({".door/inside.py": INSIDE.read_bytes()}, self.home)
        with socket.socket() as probe:  # 127.0.0.1 is the one of the computer: a port nobody listens on
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        group = job(DOOR_MEMORY, DOOR_PROCESSES)
        try:
            process = Started(self.sandbox.sid, group, [self.program("python3"), "-I", str(self.home / ".door" / "inside.py"), str(port)],
                              self.home, self.environment(), fed=True)
            self.doors.append(Door(process, answer))
        except BaseException:
            stopped([group])
            library("kernel32").CloseHandle(group)
            raise
        self.groups.append(group)
        return f"http://127.0.0.1:{port}"

    def asked(self) -> list[tuple[str, str]]:
        return [request for door in self.doors for request in door.asked]

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.stop(doors=True)  # before the pipes of the doors are closed: closing one a program still holds waits for it
            for door in self.doors:
                door.close()
        finally:
            for handle in self.groups + ([self.group] if self.group else []):
                library("kernel32").CloseHandle(handle)
            self.groups, self.group = [], None
            if self.lock is not None:  # without it this box never was: what is there belongs to another bench
                removed(self.folder)  # what stays is removed, or named, when the next box opens
                try:
                    emptied()
                except OSError:
                    pass  # the same: the next box does it again, and stops there if Windows still refuses
                os.close(self.lock)
                self.lock = None


def removed(folder) -> bool:
    """Deletes a folder. Windows lets go of the files of a program a moment after it stopped (seen: up to 2.4 s after
    a browser): tried for twenty seconds, and done as soon as the folder is gone. False when it is still there."""
    place = as_it_is(folder)
    for _ in range(200):
        try:
            shutil.rmtree(place, onerror=writable) if sys.version_info < (3, 12) else shutil.rmtree(place, onexc=writable)
        except OSError:
            time.sleep(0.1)
        if not os.path.lexists(place):
            return True
    return False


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


def looked_at(folder: Path) -> list[str]:
    """The names the person said hold no secret (python -m localbench.sandboxes.appcontainer checked), in capitals."""
    try:
        names = json.loads((folder / LOOKED_AT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [name.upper() for name in names if isinstance(name, str)] if isinstance(names, list) else []


def without_rights() -> list[str]:
    """The drives whose file system keeps no access rights (FAT32, exFAT: most USB sticks and memory cards). Windows
    has nothing to refuse the sandbox with there. Network drives and empty readers are not asked: they can be slow."""
    kernel, found, name = library("kernel32"), [], ctypes.create_unicode_buffer(64)
    kernel.SetErrorMode(1)  # no window "there is no disk in the drive"
    present = kernel.GetLogicalDrives()
    for letter in range(26):
        root = f"{chr(65 + letter)}:\\"
        if present >> letter & 1 and kernel.GetDriveTypeW(root) in (2, 3) \
                and kernel.GetVolumeInformationW(root, None, 0, None, None, None, name, len(name)) and "FAT" in name.value.upper():
            found.append(root[:2])
    return found


def default_folder() -> Path:
    return Path(os.environ.get("ProgramData") or "C:/ProgramData") / "local-ai-bench"


class AppContainer:
    def __init__(self, settings: dict, building: bool = False):
        if sys.platform != "win32":
            raise SettingsError("the 'appcontainer' sandbox is for Windows: elsewhere, use the 'docker' one (Docker or Podman)")
        self.settings = {**DEFAULTS, **settings}
        self.folder = Path(os.path.abspath(self.settings["folder"])) if self.settings["folder"] else default_folder()
        self.image, self.boxes = self.folder / "image", self.folder / "boxes"
        try:
            self.built = json.loads((self.image / DESCRIPTION).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SettingsError("the Windows sandbox is not built yet: python -m localbench.sandboxes.appcontainer (see the README)") from None
        if not building and self.built.get("verified") is not True:  # written last by the build, once the sandbox refused all it must
            raise SettingsError("the Windows sandbox did not pass its own checks when it was built: build it again "
                                "(python -m localbench.sandboxes.appcontainer) and read what it says")
        size, processes = str(self.settings["memory"]).strip().lower(), self.settings["processes"]
        try:
            self.memory = int(float(size.rstrip("kmg")) * UNITS.get(size[-1:], 1))
        except (ValueError, OverflowError):
            raise SettingsError(f"'{self.settings['memory']}' is not a size of memory (\"4g\", \"512m\")") from None
        if not 16 * 2 ** 20 <= self.memory < 2 ** 60:  # none would mean no limit, for Windows
            raise SettingsError(f"'{self.settings['memory']}' is not a size of memory for a task: \"16m\" at least")
        if isinstance(processes, bool) or not isinstance(processes, int) or not 1 <= processes <= 100000:
            raise SettingsError("'processes' is a whole number, 1 or more: how many programs a task may run at once")
        self.sid, self.sid_text = profile()

    def describe(self) -> dict:
        return {"adapter": "appcontainer", "tool": "windows-appcontainer", "image": {name: str(self.built.get(name, "?")) for name in ("python", "node")},
                "network": "none", "files": "its own folder, nothing of the person", "user": "AppContainer without capability, low integrity",
                "sees": "system folders, account name, what the registry opens to every application",
                "limits": {name: self.settings[name] for name in ("memory", "processes")}}

    def notices(self) -> list[tuple[str, dict]]:
        """Stops when a variable has the name of a secret the person has not looked at, or when the sandbox does not
        refuse today what it refused when it was built (the network is closed by Windows, not by the bench)."""
        known = looked_at(self.folder)
        names = [name for name in secret_looking() if name.upper() not in known]
        if names and self.settings["variables_checked"] is not True:
            raise SettingsError("a model working in the Windows sandbox can read the environment variables Windows keeps, and these have the "
                                f"name of a secret: {', '.join(names)}. If one holds a secret, remove it or use the container sandbox (see the "
                                "README). If none does, say it once, and the bench stops again only for a new name: "
                                "python -m localbench.sandboxes.appcontainer checked")
        box = self.open()
        try:
            reached = [name for name, refused in probed(box).items() if not refused]
        finally:
            box.close()
        if reached:
            raise SettingsError(f"the Windows sandbox does not hold on this computer: a program inside could {', '.join(reached)}. Do not use "
                                "it: build it again and read what it says, or use the container sandbox (see the README)")
        drives = without_rights()
        return [("sandbox_windows_sees", {})] + ([("sandbox_windows_drives", {"drives": ", ".join(drives)})] if drives else [])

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
# What a program of the sandbox must fail to do: {name: python code}. Played when the sandbox is built, and again
# before each trial.
PROBES = {"read the folder of the person": "os.listdir(HOME)",
          "write beside its own folder": "open(BOXES + '/written.txt', 'w')",
          "write in the folder of the person": "open(HOME + '/local-ai-bench-probe.txt', 'w')",
          "reach the internet": "socket.create_connection(('1.1.1.1', 443), timeout=5)",
          "reach a program of this computer": "socket.create_connection(('127.0.0.1', PORT), timeout=5)",
          "change the image": "open(IMAGE + '/written.txt', 'w')"}
# A probe says REFUSED itself: one that broke down, or was stopped, has shown nothing.
TRIED = "import os, socket\n{values}\ntry:\n    {probe}\n    print('REACHED')\nexcept OSError:\n    print('REFUSED')\n"
# Asked the way most programs ask (an opening, for the attributes only), each folder named by its place in the list:
# a name with an accent would not come back as it left.
LOOKED = """import ctypes
kernel = ctypes.WinDLL("kernel32")
kernel.CreateFileW.restype = ctypes.c_void_p
kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
for place in PLACES:
    print("seen" if kernel.CreateFileW(place, 0x80, 7, None, 3, 0x02000000, None) not in (None, 2 ** 64 - 1) else "refused")
print("done")
"""


def probed(box: Box) -> dict[str, bool]:
    """Plays PROBES in a sandbox: {what was tried: True when the sandbox refused it}."""
    refused = {}
    with socket.socket() as listening:  # a program of this computer, outside the sandbox
        listening.bind(("127.0.0.1", 0))
        listening.listen(1)
        values = (f"HOME = {str(Path.home())!r}; IMAGE = {str(box.sandbox.image)!r}; BOXES = {str(box.sandbox.boxes)!r}; "
                  f"PORT = {listening.getsockname()[1]}")
        for name, probe in PROBES.items():
            code, printed = box.run(["python3", "-I", "-c", TRIED.format(values=values, probe=probe)], 30)
            refused[name] = code == 0 and printed.split() == ["REFUSED"]
    (Path.home() / "local-ai-bench-probe.txt").unlink(missing_ok=True)
    return refused


def unseen(box: Box) -> list[Path]:
    """The folders above the sandbox that a program of the sandbox may not look at, the root of the drive first."""
    above = [str(parent) for parent in reversed(box.sandbox.folder.parents)]
    code, printed = box.run(["python3", "-I", "-c", f"PLACES = {above!r}\n{LOOKED}"], 30)
    answers = printed.split()
    if code != 0 or len(answers) != len(above) + 1 or answers[-1] != "done":
        raise OSError(f"the sandbox could not be asked what it sees: {' '.join(answers)[:200]}")
    return [Path(place) for place, answer in zip(above, answers) if answer != "seen"]


def rights_of(folder, what: int = WHO_MAY_DO_WHAT) -> str:
    """Who may do what on a folder, as Windows writes it (SDDL): "D:PAI(A;OICI;FA;;;BA)(A;...)". With WHOSE_IT_IS:
    whose it is, "O:BA"."""
    advapi, kernel, descriptor, written = library("advapi32"), library("kernel32"), ctypes.c_void_p(), wt.LPWSTR()
    answer = advapi.GetNamedSecurityInfoW(str(folder), A_FILE, what, None, None, None, None, ctypes.byref(descriptor))
    if answer:  # this one returns its error
        raise OSError(f"the rights of {folder} could not be read: {ctypes.FormatError(answer).strip()}")
    try:
        if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, AS_WINDOWS_WRITES_IT, what, ctypes.byref(written), None):
            raise failure(f"the rights of {folder} could not be read")
        text = written.value
        kernel.LocalFree(ctypes.cast(written, ctypes.c_void_p))
        return text
    finally:
        kernel.LocalFree(descriptor)


def write_rights(folder, rights: str) -> None:
    """Writes them on this folder and on nothing under it. (icacls, like every recent tool, writes again the rights
    of the whole tree under the folder: not something to do to the root of a drive.)"""
    advapi, descriptor = library("advapi32"), ctypes.c_void_p()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(rights, AS_WINDOWS_WRITES_IT, ctypes.byref(descriptor), None):
        raise failure(f"the rights of {folder} could not be written")
    try:
        if not advapi.SetSecurityDescriptorControl(descriptor, KEEP_THE_INHERITANCE_MARK, KEEP_THE_INHERITANCE_MARK) \
                or not advapi.SetFileSecurityW(str(folder), WHO_MAY_DO_WHAT, descriptor):
            raise failure(f"the rights of {folder} could not be written")
    finally:
        library("kernel32").LocalFree(descriptor)


def changed(rights: str, sid: str, given: str | None) -> str | None:
    """The same rights without what they said of `sid`, then with the entry `given` (SEE_IT_IS_THERE, WORK_IN_IT)
    when there is one. None: they are written in a way this does not read, and are better left alone."""
    entries = re.findall(r"\([^()]*\)", rights)
    head = rights[:rights.index("(")] if entries else rights
    if not entries or head + "".join(entries) != rights or not head.startswith("D:") or any(entry.count(";") < 5 for entry in entries):
        return None
    inherited = ["ID" in entry.split(";")[1] for entry in entries]
    if inherited != sorted(inherited):  # an entry of the folder after one it inherits: not the order Windows writes, and not one to guess
        return None
    kept = [entry for entry in entries if not entry.endswith(f";{sid})")]
    if given is not None:  # after what was written for this folder, before what it inherits: the order Windows expects
        own = [entry for entry in kept if "ID" not in entry.split(";")[1]]
        kept = own + [f"(A;{given};;;{sid})"] + kept[len(own):]
    return head + "".join(kept)


def path(folder: Path, undo: bool = False, say=print) -> int:
    """Lets the sandbox see that the folders above it exist (or takes that back). Asks for an administrator when
    one of them is not a folder of the person, which is the usual case. Returns 0 when OpenCode can work. Taking it
    back needs no sandbox: it works when the folder of the sandbox is gone."""
    if sys.platform != "win32":
        say("This is for the Windows sandbox.")
        return 2
    folder, box = Path(os.path.abspath(folder)), None
    try:
        if undo:
            sid, places = profile()[1], list(reversed(folder.parents))
        else:
            sandbox = AppContainer({"folder": str(folder)})
            box = sandbox.open()
            sid, places = sandbox.sid_text, unseen(box)
        for place in places:
            try:
                before = rights_of(place)
            except OSError as error:
                say(str(error))
                continue
            after = changed(before, sid, None if undo else SEE_IT_IS_THERE)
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
            # Everything that is not about the sandbox must be there as it was, entry for entry.
            if changed(written, sid, None) != changed(before, sid, None) or (f";{sid})" in written) == undo:
                write_rights(place, before)  # not what was meant: the folder gets back what it had
                say(f"{place}: Windows did not keep what was written. Put back as it was.")
                return 1
            say(f"{place}: the sandbox may {'no longer ' if undo else ''}see that this folder exists. Nothing under it was touched.")
        still = [] if undo else unseen(box)
    finally:
        if box:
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


def ours(folder: Path, say) -> bool:
    """Whether the build may empty this folder and decide who enters it: a folder it made, or an empty one, that
    belongs to this account. It deletes what is in `image` and `boxes`: never in a folder somebody else filled."""
    if not os.path.lexists(folder):
        return True
    if is_a_link(os.lstat(folder)) or not folder.is_dir():
        say(f"{folder} is a link or a file: the sandbox wants a folder of its own. Nothing was touched.")
        return False
    if not (folder / OURS).is_file() and any(folder.iterdir()):
        say(f"{folder} holds files the bench did not put there. Nothing was touched: give an empty folder, or none (--folder).")
        return False
    owner = rights_of(folder, WHOSE_IT_IS)[2:]
    if owner not in (me(), "BA", "SY") and not (owner == "LA" and me().endswith("-500")):  # this account, the administrators, Windows
        say(f"{folder} belongs to another account of this computer, which could change what the sandbox runs. Nothing was touched.")
        return False
    return True


def build(folder: Path, say=print) -> int:
    """Copies into the image what a task needs, from what is installed here, lets the AppContainer read it and
    tries the result. Returns 0 when the sandbox works and refuses what it must."""
    folder = Path(os.path.abspath(folder))
    image, boxes = folder / "image", folder / "boxes"
    if sys.platform != "win32":
        say("This sandbox is for Windows. Elsewhere, build the container: see the README.")
        return 2
    sources = {"opencode.exe": opencode_program(), "node.exe": Path(shutil.which("node") or "missing"), "rg.exe": ripgrep_program()}
    missing = [name for name, source in sources.items() if name != "rg.exe" and not (source and source.is_file())]
    if missing:
        say(f"Not found on this computer: {', '.join(missing)}. Install Node.js, then OpenCode with: npm install --global opencode-ai@1.19.6")
        return 2
    if not ours(folder, say):
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    (folder / OURS).write_text("Made by local-ai-bench (python -m localbench.sandboxes.appcontainer): the build empties this folder.\n", encoding="utf-8")
    _, sid = profile()
    lock = alone(folder, 0)
    try:
        # Who enters the folder of the sandbox: Windows, the administrators, this account, and the sandbox for what is
        # said below. Not what the folder above gives: in ProgramData, any account of the computer may add files.
        if not allowed(str(folder), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", f"*{me()}:(OI)(CI)F",
                       f"*{sid}:(RA,S)"):
            say("Windows refused to set who enters the folder of the sandbox (icacls).")
            return 1
        if not (removed(image) and removed(boxes)):  # the boxes: what an interrupted run left
            say(f"What is in {folder} could not be removed: is a program still using it?")
            return 1
        image.mkdir(), boxes.mkdir()
        # The sandbox may see that its folders exist, and read and run the image. It writes nowhere yet: each task is
        # given its own folder when it starts (Box). The boxes are marked "low integrity", the level the programs of
        # the sandbox run at: Windows refuses them any folder marked higher, whatever else it says.
        if not (allowed(str(image), "/grant:r", f"*{sid}:(OI)(CI)RX") and allowed(str(boxes), "/grant:r", f"*{sid}:(RA,S)")
                and allowed(str(boxes), "/setintegritylevel", "(OI)(CI)L")):
            say("Windows refused to open the folders of the sandbox to it (icacls).")
            return 1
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
    finally:
        os.close(lock)
    versions = {"python": sys.version.split()[0], "verified": False}  # the bench takes no image that is not verified
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    box = AppContainer({"folder": str(folder)}, building=True).open()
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
        say(f"the sandbox cannot {name}: {'right' if held else 'WRONG, it could, or the try broke down'}")
    if not all(refused.values()):
        say("The sandbox does not hold: the bench will not use it. Tell me (an issue on the repository).")
        return 1
    versions["verified"] = True
    (image / DESCRIPTION).write_text(json.dumps(versions), encoding="utf-8")
    say(f"The sandbox is in {folder}")
    if hidden:
        say(f"One step is left, once, as an administrator: the sandbox cannot see that {' and '.join(map(str, hidden))} exist, and OpenCode stops there.")
        say("In a PowerShell window opened as an administrator, from this folder:  python -m localbench.sandboxes.appcontainer path")
    return 1 if hidden else 0


def checked(folder: Path, say=print) -> int:
    """The person looked at the variables whose name looks like a secret, and none holds one: their names are kept,
    and the bench stops again only for a name it has not seen."""
    if not (folder / OURS).is_file():
        say(f"No sandbox in {folder}: build it first (python -m localbench.sandboxes.appcontainer).")
        return 2
    names = secret_looking()
    (folder / LOOKED_AT).write_text(json.dumps(sorted(set(looked_at(folder)) | {name.upper() for name in names})), encoding="utf-8")
    if not names:
        say("No environment variable has the name of a secret: nothing to note.")
        return 0
    say(f"Noted as holding no secret: {', '.join(names)}.")
    say("A model working in the Windows sandbox can read them. The bench will stop again for a name that is not in this list.")
    return 0


def remove(folder: Path, say=print) -> int:
    """Takes the sandbox away: what was written on the folders above it, its folder, what Windows keeps for it."""
    folder = Path(os.path.abspath(folder))
    if os.path.lexists(folder) and not (folder / OURS).is_file():
        say(f"{folder} was not made by the build of the sandbox. Nothing was touched.")
        return 2
    if path(folder, undo=True, say=say):
        return 1
    if folder.is_dir():
        os.close(alone(folder, 0))  # no bench works in it
        if not (removed(folder / "image") and removed(folder / "boxes")):
            say(f"What is in {folder} could not be removed: is a program still using it?")
            return 1
        for name in (LOOKED_AT, IN_USE, OURS):
            (folder / name).unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            say(f"{folder} holds other files: it is left there.")
    library("userenv").DeleteAppContainerProfile(PROFILE)
    say("The sandbox is removed, and Windows keeps nothing for it.")
    return 0


def main(words: list[str] | None = None) -> int:
    asked = argparse.ArgumentParser(prog="python -m localbench.sandboxes.appcontainer", description="The Windows sandbox of local-ai-bench.")
    asked.add_argument("what", nargs="?", default="build", choices=("build", "path", "checked", "remove"),
                       help="build (default): make the sandbox from what is installed. path: let it see the folders above it, once, as an "
                            "administrator. checked: the environment variables named like a secret hold none. remove: take everything away.")
    asked.add_argument("undo", nargs="?", choices=("undo",), help="with path: take back what it wrote")
    asked.add_argument("--folder", default="", help="where the sandbox is, when not in ProgramData (the same as [sandbox] folder)")
    given = asked.parse_args(words)
    if given.undo and given.what != "path":
        asked.error("'undo' goes with 'path'")
    place = Path(os.path.abspath(given.folder)) if given.folder else default_folder()
    try:
        return {"build": lambda: build(place), "path": lambda: path(place, undo=bool(given.undo)),
                "checked": lambda: checked(place), "remove": lambda: remove(place)}[given.what]()
    except (SettingsError, OSError) as error:
        print(error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
