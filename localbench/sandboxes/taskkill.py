"""Runs INSIDE the Windows sandbox, in place of the taskkill of Windows: stops a program, with what it started.

The taskkill of Windows asks WMI for the list of programs. WMI is refused to an AppContainer, and taskkill then
waits for ever instead of failing. OpenCode calls it to stop a command: the task stood still until its time limit,
and counted as failed by the model (seen on 30 December 2026). This one takes the list from a call of Windows that
needs no service, and stops only what Windows lets a program of the sandbox stop: the programs of the sandbox.

This file is copied into the sandbox as it is: standard library only, and no import from the bench.

    python taskkill.py [/F] [/T] /PID <number> | /IM <name>      (each /PID or /IM may be given several times)

Exit code, as the one of Windows: 0 stopped, 1 not stopped or not understood, 128 no such program. /F is always
meant: a program without a window has no other way to be asked.
"""
import ctypes
import sys
from ctypes import wintypes as wt

DONE, FAILED, NOT_THERE = 0, 1, 128
EVERY_PROGRAM, NO_LIST = 0x2, ctypes.c_void_p(-1).value  # TH32CS_SNAPPROCESS, INVALID_HANDLE_VALUE
TO_STOP, TO_LOOK = 0x0001, 0x1000  # PROCESS_TERMINATE, PROCESS_QUERY_LIMITED_INFORMATION


class PROGRAM(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t), ("module", wt.DWORD),
                ("threads", wt.DWORD), ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD), ("name", wt.WCHAR * 260)]


def library():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, gives, takes in (("CreateToolhelp32Snapshot", wt.HANDLE, [wt.DWORD, wt.DWORD]),
                               ("Process32FirstW", wt.BOOL, [wt.HANDLE, ctypes.POINTER(PROGRAM)]),
                               ("Process32NextW", wt.BOOL, [wt.HANDLE, ctypes.POINTER(PROGRAM)]),
                               ("OpenProcess", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]),
                               ("TerminateProcess", wt.BOOL, [wt.HANDLE, wt.UINT]),
                               ("GetProcessTimes", wt.BOOL, [wt.HANDLE] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4),
                               ("CloseHandle", wt.BOOL, [wt.HANDLE])):
        function = getattr(kernel, name)
        function.restype, function.argtypes = gives, takes
    return kernel


def running(kernel) -> dict[int, tuple[int, str]]:
    """{number of the program: (number of the one that started it, name)}"""
    listed, one = kernel.CreateToolhelp32Snapshot(EVERY_PROGRAM, 0), PROGRAM()
    if listed in (None, NO_LIST):
        raise OSError(f"no list of the programs: {ctypes.FormatError(ctypes.get_last_error()).strip()}")
    one.size, found = ctypes.sizeof(PROGRAM), {}
    try:
        more = kernel.Process32FirstW(listed, ctypes.byref(one))
        while more:
            found[one.pid] = (one.parent, one.name)
            more = kernel.Process32NextW(listed, ctypes.byref(one))
    finally:
        kernel.CloseHandle(listed)
    return found


def started_at(kernel, pid: int) -> int | None:
    """When a program started, or None when Windows does not say."""
    handle = kernel.OpenProcess(TO_LOOK, False, pid)
    if not handle:
        return None
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]
        return times[0].value if kernel.GetProcessTimes(handle, *map(ctypes.byref, times)) else None
    finally:
        kernel.CloseHandle(handle)


def with_what_it_started(pid: int, programs: dict[int, tuple[int, str]], since=lambda pid: None) -> list[int]:
    """The program, then those it started, then those they started. Windows gives the number of a program that ended to
    a new one: a program older than the one that would have started it (`since`) is not one of its own."""
    family = [pid]
    for parent in family:  # grows while it is read
        born = since(parent)
        for child, (starter, _) in programs.items():
            if starter == parent and child not in family:
                age = since(child)
                if born is None or age is None or age >= born:
                    family.append(child)
    return family


def understood(words: list[str]) -> tuple[list[int], list[str], bool] | None:
    """What was asked: (numbers, names, with what they started), or None when it is not understood."""
    pids, names, tree, waiting = [], [], False, list(words)
    while waiting:
        word = waiting.pop(0).lower().replace("-", "/", 1)
        if word == "/t":
            tree = True
        elif word in ("/pid", "/im") and waiting:
            value = waiting.pop(0)
            if word == "/im":
                names.append(value.lower())
            elif value.isascii() and value.isdigit():
                pids.append(int(value))
            else:
                return None
        elif word != "/f":
            return None
    return (pids, names, tree) if pids or names else None


def main(words: list[str]) -> int:
    asked = understood(words)
    if asked is None:
        print("ERROR: only /F, /T, /PID <number> and /IM <name> are understood in this sandbox.")
        return FAILED
    (pids, names, tree), kernel, answer = asked, library(), DONE
    programs = running(kernel)
    for name in names:
        found = [pid for pid, (_, called) in programs.items() if called.lower() == name]
        pids += found
        if not found:
            print(f'ERROR: The process "{name}" not found.')
            answer = NOT_THERE
    for pid in pids:
        if pid not in programs:
            print(f'ERROR: The process "{pid}" not found.')
            answer = NOT_THERE
            continue
        for one in with_what_it_started(pid, programs, lambda number: started_at(kernel, number)) if tree else [pid]:
            handle = kernel.OpenProcess(TO_STOP, False, one)
            stopped = bool(handle) and bool(kernel.TerminateProcess(handle, 1))
            if handle:
                kernel.CloseHandle(handle)
            if stopped:
                print(f"SUCCESS: The process with PID {one} has been terminated.")
            elif one == pid:  # one of its own that ended by itself in between is no failure
                print(f"ERROR: The process with PID {one} could not be terminated.")
                answer = FAILED
    return answer


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
