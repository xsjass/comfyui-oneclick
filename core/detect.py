"""Read-only detection of OS, GPU, VRAM, RAM and usable Python installs."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import config


@dataclass
class PythonCandidate:
    path: str
    version: tuple


@dataclass
class SystemInfo:
    os: str = "unknown"
    gpu_vendor: str = "unknown"
    gpu_name: str = "Not detected"
    vram_mb: int = 0
    driver: str = ""
    ram_gb: float = 0.0
    cpu_cores: int = 0
    pythons: list = field(default_factory=list)

    @property
    def vram_gb(self) -> float:
        return self.vram_mb / 1024.0

    @property
    def best_python(self):
        return self.pythons[0] if self.pythons else None


def _run(cmd, timeout=15):
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.TimeoutExpired):
        return None, "", ""


def _detect_nvidia():
    rc, out, _ = _run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"]
    )
    if rc != 0 or not out.strip():
        return None
    parts = [p.strip() for p in out.strip().splitlines()[0].split(",")]
    if not parts or not parts[0]:
        return None
    vram = 0
    if len(parts) > 1:
        try:
            vram = int(float(parts[1]))
        except ValueError:
            vram = 0
    driver = parts[2] if len(parts) > 2 else ""
    return {"vendor": "nvidia", "name": parts[0], "vram_mb": vram, "driver": driver}


def _vendor_from_name(name):
    n = (name or "").lower()
    if any(k in n for k in ("nvidia", "geforce", "rtx", "gtx", "quadro")):
        return "nvidia"
    if any(k in n for k in ("amd", "radeon")):
        return "amd"
    if "intel" in n or "arc" in n:
        return "intel"
    return "unknown"


def _wddm_to_cuda_driver(driver_version):
    digits = re.sub(r"\D", "", driver_version or "")
    if len(digits) >= 5:
        tail = digits[-5:]
        return f"{tail[:3]}.{tail[3:]}"
    return ""


def _detect_gpu_windows():
    rc, out, _ = _run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress",
        ]
    )
    if rc != 0 or not out.strip():
        return None
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return None
    entries = [e for e in (data if isinstance(data, list) else [data]) if isinstance(e, dict) and e.get("Name")]
    if not entries:
        return None

    def entry_ram(e):
        try:
            ram = int(e.get("AdapterRAM") or 0)
        except (TypeError, ValueError):
            ram = 0
        return ram if ram > 0 else 0

    def score(e):
        rank = {"nvidia": 0, "amd": 1, "intel": 2, "unknown": 3}.get(_vendor_from_name(e.get("Name")), 3)
        return (rank, -entry_ram(e))

    entries.sort(key=score)
    best = entries[0]
    name = str(best.get("Name"))
    vendor = _vendor_from_name(name)
    driver = _wddm_to_cuda_driver(str(best.get("DriverVersion") or "")) if vendor == "nvidia" else ""
    return {"vendor": vendor, "name": name, "vram_mb": entry_ram(best), "driver": driver}


def _detect_gpu_mac():
    rc, out, _ = _run(["system_profiler", "SPDisplaysDataType"], timeout=30)
    if rc != 0 or not out:
        return None
    if "Apple" in out:
        return {"vendor": "apple", "name": "Apple Silicon GPU", "vram_mb": 0, "driver": ""}
    m = re.search(r"Chipset Model:\s*(.+)", out)
    name = m.group(1).strip() if m else "GPU"
    vendor = _vendor_from_name(name)
    if vendor == "unknown":
        return None
    return {"vendor": vendor, "name": name, "vram_mb": 0, "driver": ""}


def _detect_gpu_linux():
    rc, out, _ = _run(["lspci"])
    if rc != 0:
        return None
    for line in out.splitlines():
        if "VGA compatible controller" in line or "3D controller" in line:
            name = line.split(":", 2)[-1].strip()
            vendor = _vendor_from_name(name)
            if vendor != "unknown":
                return {"vendor": vendor, "name": name, "vram_mb": 0, "driver": ""}
    return None


def _detect_ram_gb():
    syst = platform.system()
    try:
        if syst == "Windows":

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return stat.ullTotalPhys / 1024**3
        elif syst == "Darwin":
            rc, out, _ = _run(["sysctl", "-n", "hw.memsize"])
            if rc == 0 and out.strip().isdigit():
                return int(out.strip()) / 1024**3
        else:
            path = Path("/proc/meminfo")
            if path.is_file():
                for line in path.read_text().splitlines():
                    if line.startswith("MemTotal:"):
                        return int(line.split()[1]) / 1024**2
    except Exception:
        pass
    return 0.0


def _python_version(path):
    rc, out, err = _run([path, "--version"], timeout=12)
    m = re.search(r"Python\s+(\d+)\.(\d+)(?:\.(\d+))?", (out or "") + (err or ""))
    if rc != 0 or not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def find_pythons():
    found = {}

    def add(path):
        if not path:
            return
        path = str(Path(path))
        try:
            key = os.path.normcase(os.path.abspath(path))
        except OSError:
            return
        if key in found or not os.path.isfile(path):
            return
        ver = _python_version(path)
        if not ver:
            return
        if not (config.MIN_PYTHON <= ver[:2] <= config.MAX_PYTHON):
            return
        found[key] = PythonCandidate(path=path, version=ver)

    rc, out, _ = _run(["py", "-0p"])
    if rc == 0:
        for line in out.splitlines():
            m = re.search(r"-V:\d+\.\d+\s*\*?\s*(.+\.exe)\s*$", line.strip(), re.IGNORECASE)
            if m:
                add(m.group(1))
    for name in ("python", "python3", "python3.12", "python3.11", "python3.10"):
        p = shutil.which(name)
        if p:
            add(p)

    pref = {12: 0, 11: 1, 10: 2}
    return sorted(found.values(), key=lambda c: (pref.get(c.version[1], 9), -c.version[2]))


def detect_system() -> SystemInfo:
    info = SystemInfo()
    syst = platform.system()
    info.os = {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(syst, "unknown")
    info.cpu_cores = os.cpu_count() or 0
    info.ram_gb = round(_detect_ram_gb(), 1)

    gpu = _detect_nvidia()
    if gpu is None and info.os == "windows":
        gpu = _detect_gpu_windows()
    if gpu is None and info.os == "linux":
        gpu = _detect_gpu_linux()
    if gpu is None and info.os == "mac":
        gpu = _detect_gpu_mac()
    if gpu:
        info.gpu_vendor = gpu["vendor"]
        info.gpu_name = gpu["name"]
        info.vram_mb = gpu.get("vram_mb") or 0
        info.driver = gpu.get("driver") or ""
    if info.os == "mac" and info.gpu_vendor == "unknown":
        info.gpu_vendor = "apple"
        info.gpu_name = info.gpu_name if info.gpu_name != "Not detected" else "Apple GPU"

    info.pythons = find_pythons()
    return info
