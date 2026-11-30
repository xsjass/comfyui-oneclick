"""Locate or bootstrap a Python environment for ComfyUI and run pip installs."""

from __future__ import annotations

import os
import queue as queue_mod
import re
import subprocess
import threading
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import config
from .downloader import Cancelled, _check_cancel, download


@dataclass
class PythonEnv:
    python: Path
    kind: str
    root: Path


def _run(cmd, timeout=120):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )


def pip_ok(python: Path) -> bool:
    try:
        res = _run([str(python), "-m", "pip", "--version"], timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return res.returncode == 0


def _venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _patch_pth(embedded_dir: Path):
    pth_files = list(embedded_dir.glob("python*._pth"))
    if not pth_files:
        raise RuntimeError("portable Python archive did not contain a ._pth file")
    pth = pth_files[0]
    lines = []
    for line in pth.read_text().splitlines():
        stripped = line.strip()
        if stripped == "#import site":
            lines.append("import site")
        else:
            lines.append(line)
    if not any(l.strip().replace("/", "\\").lower() == "lib\\site-packages" for l in lines):
        lines.append("Lib\\site-packages")
    pth.write_text("\n".join(lines) + "\n")


def _bootstrap_pip(embedded_dir: Path, ui):
    exe = embedded_dir / "python.exe"
    get_pip = embedded_dir / "get-pip.py"
    ui.log("Bootstrapping pip for portable Python...")
    download(config.GET_PIP_URL, get_pip, cancel=ui.cancel, log=ui.log)
    res = _run([str(exe), str(get_pip), "--no-warn-script-location"], timeout=600)
    get_pip.unlink(missing_ok=True)
    if res.returncode != 0 or not pip_ok(exe):
        raise RuntimeError(
            "failed to bootstrap pip for portable Python:\n" + (res.stderr or res.stdout or "").strip()
        )


def ensure_env(install_dir: Path, sys_info, ui) -> PythonEnv:
    install_dir = Path(install_dir)

    if os.name == "nt":
        embedded_dir = install_dir / "python"
        embedded_exe = embedded_dir / "python.exe"
        if embedded_exe.is_file():
            if pip_ok(embedded_exe):
                ui.log(f"Using bundled Python at {embedded_dir}")
                return PythonEnv(embedded_exe, "embedded", embedded_dir)
            ui.log("Bundled Python found but pip is broken - repairing...")
            _patch_pth(embedded_dir)
            _bootstrap_pip(embedded_dir, ui)
            return PythonEnv(embedded_exe, "embedded", embedded_dir)

    candidate = sys_info.best_python
    if candidate is not None:
        venv_dir = install_dir / "venv"
        venv_exe = _venv_python(venv_dir)
        if venv_exe.is_file() and pip_ok(venv_exe):
            ui.log(f"Using existing virtual environment at {venv_dir}")
            return PythonEnv(venv_exe, "venv", venv_dir)
        ver = ".".join(str(v) for v in candidate.version)
        ui.log(f"Creating virtual environment (Python {ver})...")
        ui.status("Creating virtual environment...")
        clear = ["--clear"] if venv_dir.exists() else []
        res = _run([candidate.path, "-m", "venv", *clear, str(venv_dir)], timeout=600)
        if res.returncode != 0 or not venv_exe.is_file():
            raise RuntimeError(
                "failed to create virtual environment:\n" + (res.stderr or res.stdout or "").strip()
            )
        return PythonEnv(venv_exe, "venv", venv_dir)

    if os.name != "nt":
        raise RuntimeError(
            "no Python 3.10-3.12 found. Install Python 3.12 from https://www.python.org and retry."
        )

    ui.log(
        f"No suitable Python found - downloading portable Python {config.EMBED_PYTHON_VERSION}"
        " (no admin rights required)..."
    )
    ui.status("Downloading portable Python...")
    embedded_dir = install_dir / "python"
    zip_path = install_dir / "python-embed.zip"
    download(
        config.EMBED_PYTHON_URL,
        zip_path,
        progress=lambda d, t, s: ui.subprogress(d / t if t else 0.0),
        cancel=ui.cancel,
        log=ui.log,
    )
    ui.subprogress(1.0)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(embedded_dir)
    zip_path.unlink()
    _patch_pth(embedded_dir)
    _bootstrap_pip(embedded_dir, ui)
    ui.log(f"Portable Python ready at {embedded_dir}")
    return PythonEnv(embedded_dir / "python.exe", "embedded", embedded_dir)


def pip_install(python: Path, args, ui):
    _check_cancel(ui.cancel)
    cmd = [str(python), "-m", "pip", "install", "--no-warn-script-location", "--progress-bar=off"]
    cmd += [str(a) for a in args]
    ui.pip_line("pip install " + " ".join(str(a) for a in args))
    env = dict(os.environ)
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    lines = queue_mod.Queue()

    def reader():
        try:
            for line in proc.stdout:
                lines.put(line.rstrip())
        except Exception:
            pass
        lines.put(None)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        while True:
            _check_cancel(ui.cancel)
            try:
                line = lines.get(timeout=0.5)
            except queue_mod.Empty:
                continue
            if line is None:
                break
            if line.strip():
                ui.pip_line(line)
        rc = proc.wait()
    except Cancelled:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise
    if rc != 0:
        raise RuntimeError(f"pip install failed (exit code {rc}) for: {' '.join(str(a) for a in args)}")


def torch_wheel(index, python, package="torch"):
    if os.name != "nt":
        return None
    res = _run(
        [str(python), "-c", "import sys; print(f'cp{sys.version_info.major}{sys.version_info.minor}')"],
        timeout=60,
    )
    if res.returncode != 0:
        return None
    cp = res.stdout.strip().splitlines()[-1]
    page = f"{index.rstrip('/')}/{package}/"
    req = urllib.request.Request(page, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    best = None
    for href in re.findall(r'href="([^"]+)"', html):
        href = href.split("#")[0]
        name = urllib.parse.unquote(href.rstrip("/").split("/")[-1])
        if not name.startswith(f"{package}-") or not name.endswith(".whl"):
            continue
        parts = name[len(package) + 1:-4].split("-")
        if len(parts) < 4 or parts[1] != cp or parts[2] != cp or parts[-1] != "win_amd64":
            continue
        ver = parts[0].split("+")[0]
        try:
            key = tuple(int(p) for p in ver.split("."))
        except ValueError:
            continue
        if best is None or key > best[0]:
            best = (key, urllib.parse.urljoin(page, href), name)
    if best is None:
        return None
    return best[1], best[2]


def torch_plan(sys_info):
    vendor = sys_info.gpu_vendor
    if vendor == "nvidia":
        try:
            driver = float((sys_info.driver or "").split("-")[0])
        except ValueError:
            driver = 0.0
        note = "" if driver >= 528 else "Your NVIDIA driver looks old; update it from nvidia.com for best results."
        return {
            "label": "PyTorch cu128 (CUDA)",
            "packages": ["torch", "torchvision", "torchaudio"],
            "index": config.TORCH_INDEX_CU128,
            "note": note,
            "mode": "cuda",
        }
    if vendor in ("amd", "intel"):
        return {
            "label": "PyTorch + DirectML",
            "packages": ["torch-directml"],
            "index": None,
            "note": "DirectML enables AMD/Intel GPUs on Windows; NVIDIA CUDA is faster for generation.",
            "mode": "directml",
        }
    if vendor == "apple":
        return {
            "label": "PyTorch (Apple Metal / MPS)",
            "packages": ["torch", "torchvision", "torchaudio"],
            "index": None,
            "note": "Apple Silicon uses the built-in Metal (MPS) acceleration.",
            "mode": "mps",
        }
    return {
        "label": "PyTorch (CPU only)",
        "packages": ["torch", "torchvision", "torchaudio"],
        "index": config.TORCH_INDEX_CPU,
        "note": "No supported GPU detected - ComfyUI will run on CPU, which is slow.",
        "mode": "cpu",
    }
