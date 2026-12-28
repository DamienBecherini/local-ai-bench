"""The computer, as far as it can be read without any extra library: what is needed to compare two results.

Names and sizes of hardware only: no user name, no computer name, no path, no serial number.
Each piece of information has one function per system, listed in a table at the end of its section:
supporting another system is adding a function and a line.
"""
from __future__ import annotations

import json
import math
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

SYSTEM = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def run(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gigabytes(size: int | float) -> int:
    return math.ceil(size / 2 ** 30)  # 31.4 GB seen by the system is a 32 GB computer


# ---------------------------------------------------------------------------------------------------
# Graphics cards: {"name", "vram_gb", "vram_used_mb", "driver", "source"}; a value is None when unknown.

def card(name: str, source: str, vram_gb: int | None = None, vram_used_mb: int | None = None, driver: str | None = None) -> dict:
    return {"name": name, "vram_gb": vram_gb, "vram_used_mb": vram_used_mb, "driver": driver, "source": source}


def parse_nvidia_smi(output: str) -> list[dict]:
    cards = []
    for line in output.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) < 4 or not fields[-3].isdigit():
            continue
        cards.append(card(", ".join(fields[:-3]), "nvidia-smi", vram_gb=round(int(fields[-3]) / 1024),
                          vram_used_mb=int(fields[-2]) if fields[-2].isdigit() else None, driver=fields[-1] or None))
    return cards


def nvidia_cards() -> list[dict]:
    """NVIDIA cards on any system, with the memory already in use: another program on the card changes a result."""
    return parse_nvidia_smi(run("nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
                                "--format=csv,noheader,nounits"))


def windows_cards() -> list[dict]:
    """Every display adapter Windows knows, from the registry (the memory size given by WMI stops at 4 GB)."""
    import winreg
    cards, root = [], r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as adapters:
            for index in range(winreg.QueryInfoKey(adapters)[0]):
                try:
                    with winreg.OpenKey(adapters, winreg.EnumKey(adapters, index)) as adapter:
                        value = lambda name: winreg.QueryValueEx(adapter, name)[0]  # noqa: E731
                        name = value("DriverDesc")
                        try:
                            size = value("HardwareInformation.qwMemorySize")
                        except OSError:
                            size = None
                        try:
                            driver = value("DriverVersion")
                        except OSError:
                            driver = None
                        cards.append(card(name, "windows registry", driver=driver,
                                          vram_gb=gigabytes(size) if isinstance(size, int) and size > 0 else None))
                except OSError:
                    continue
    except OSError:
        pass
    return cards


def parse_system_profiler(output: str) -> list[dict]:
    """macOS. A Mac with an Apple chip has no separate graphics memory: the model uses the RAM (vram_gb stays unknown)."""
    try:
        displays = json.loads(output).get("SPDisplaysDataType") or []
    except ValueError:
        return []
    cards = []
    for display in displays:
        memory = re.search(r"(\d+)\s*(GB|MB)", str(display.get("spdisplays_vram") or display.get("spdisplays_vram_shared") or ""))
        size = None if not memory else int(memory[1]) if memory[2] == "GB" else gigabytes(int(memory[1]) * 2 ** 20)
        cards.append(card(display.get("sppci_model") or display.get("_name") or "?", "system_profiler", vram_gb=size))
    return cards


def macos_cards() -> list[dict]:
    return parse_system_profiler(run("system_profiler", "SPDisplaysDataType", "-json"))


VENDORS = {"0x1002": "AMD", "0x8086": "Intel", "0x10de": "NVIDIA"}


def linux_cards(root: Path = Path("/sys/class/drm")) -> list[dict]:
    """Linux without nvidia-smi: what the kernel shows in /sys. The memory size is only given by the AMD driver."""
    cards = []
    for folder in sorted(root.glob("card[0-9]")) if root.is_dir() else []:
        device = folder / "device"
        read = lambda name: (device / name).read_text().strip() if (device / name).is_file() else ""  # noqa: E731
        try:
            vendor, model, size = read("vendor"), read("device"), read("mem_info_vram_total")
            slot = device.resolve().name
        except OSError:
            continue
        if not vendor:
            continue
        name = ""
        for line in run("lspci", "-s", slot).splitlines():  # "01:00.0 VGA compatible controller: <name>"
            name = line.split(": ", 1)[-1].strip()
        cards.append(card(name or f"{VENDORS.get(vendor, vendor)} {model}", "linux /sys",
                          vram_gb=gigabytes(int(size)) if size.isdigit() and int(size) > 0 else None))
    return cards


OTHER_CARDS = {"windows": windows_cards, "macos": macos_cards, "linux": linux_cards}


def graphics_cards() -> list[dict]:
    """NVIDIA cards when nvidia-smi answers (they are the ones that run the model); otherwise what the system lists."""
    try:
        return nvidia_cards() or OTHER_CARDS[SYSTEM]()
    except Exception:  # a result without the card name is better than no result: --gpu gives it by hand
        return []


# ---------------------------------------------------------------------------------------------------
# Memory: (total, available) in bytes.

def windows_memory() -> tuple[int, int]:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "available", "c", "d", "e", "f", "g")]
    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total, status.available


def parse_vm_stat(output: str) -> int:
    page = int(re.search(r"page size of (\d+) bytes", output)[1])
    pages = {name: int(count) for name, count in re.findall(r"Pages ([a-z ]+):\s+(\d+)\.", output)}
    return (pages["free"] + pages.get("inactive", 0)) * page


def macos_memory() -> tuple[int, int | None]:
    total = int(run("sysctl", "-n", "hw.memsize"))
    try:
        return total, parse_vm_stat(run("vm_stat"))
    except (TypeError, KeyError, ValueError):
        return total, None


def parse_meminfo(text: str) -> tuple[int, int | None]:
    fields = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
    kilobytes = lambda name: int(fields[name].split()[0]) * 1024  # noqa: E731
    return kilobytes("MemTotal"), kilobytes("MemAvailable") if "MemAvailable" in fields else None


def linux_memory() -> tuple[int, int | None]:
    return parse_meminfo(Path("/proc/meminfo").read_text())


MEMORY = {"windows": windows_memory, "macos": macos_memory, "linux": linux_memory}


def memory() -> tuple[int | None, float | None]:
    """RAM of the computer in gigabytes, and how much was free when the trial started."""
    try:
        total, available = MEMORY[SYSTEM]()
        return gigabytes(total), None if available is None else round(available / 2 ** 30, 1)
    except Exception:
        return None, None


# ---------------------------------------------------------------------------------------------------
# Processor.

def windows_cpu() -> str:
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()


def macos_cpu() -> str:
    return run("sysctl", "-n", "machdep.cpu.brand_string")


def linux_cpu() -> str:
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.lower().startswith(("model name", "hardware")):
            return line.split(":", 1)[1].strip()
    return ""


CPU = {"windows": windows_cpu, "macos": macos_cpu, "linux": linux_cpu}


def cpu_name() -> str:
    try:
        return CPU[SYSTEM]() or platform.processor()
    except Exception:
        return platform.processor()


# ---------------------------------------------------------------------------------------------------
# Power: a laptop on battery is slower. "mains", "battery" or None when it cannot be told.

def windows_power() -> str | None:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("line", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    status = Status()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
    return {0: "battery", 1: "mains"}.get(status.line)


def macos_power() -> str | None:
    text = run("pmset", "-g", "batt")
    return "mains" if "AC Power" in text else "battery" if "Battery Power" in text else None


def linux_power(root: Path = Path("/sys/class/power_supply")) -> str | None:
    states = {}
    for supply in root.glob("*") if root.is_dir() else []:
        try:
            states[(supply / "type").read_text().strip()] = {name: (supply / name).read_text().strip()
                                                             for name in ("online", "status") if (supply / name).is_file()}
        except OSError:
            continue
    if "Mains" in states and "online" in states["Mains"]:
        return "mains" if states["Mains"]["online"] == "1" else "battery"
    if "Battery" in states and "status" in states["Battery"]:
        return "battery" if states["Battery"]["status"] == "Discharging" else "mains"
    return None  # a desktop computer


POWER = {"windows": windows_power, "macos": macos_power, "linux": linux_power}


def power() -> str | None:
    try:
        return POWER[SYSTEM]()
    except Exception:
        return None


# ---------------------------------------------------------------------------------------------------

def system_version() -> str:
    if SYSTEM == "macos":
        return platform.mac_ver()[0]
    if SYSTEM == "windows":
        return f"{platform.release()} ({platform.version()})"
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except OSError:
        name = ""
    kernel = platform.release()
    return f"{name}, kernel {kernel}" if name else kernel


def describe(gpu_name: str | None = None) -> dict:
    """Everything the result file says about the computer. `gpu_name` replaces the detection (--gpu)."""
    ram, available = memory()
    return {"system": platform.system(), "system_version": system_version(), "architecture": platform.machine(),
            "gpu": [card(gpu_name, "given by hand")] if gpu_name else graphics_cards(),
            "ram_gb": ram, "ram_available_gb": available, "cpu": cpu_name(), "cpu_threads": os.cpu_count(),
            "power": power(), "python": platform.python_version()}
