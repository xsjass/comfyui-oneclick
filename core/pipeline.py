"""End-to-end install orchestration with weighted progress reporting."""

from __future__ import annotations

import json
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import config, launcher
from .downloader import Cancelled, _check_cancel, download, download_and_extract_zip
from .python_env import ensure_env, pip_install, torch_plan, torch_wheel


@dataclass
class InstallOptions:
    install_dir: Path
    model: str = "auto"
    install_manager: bool = True
    desktop_shortcut: bool = True

    @property
    def comfyui_dir(self) -> Path:
        return Path(self.install_dir) / "ComfyUI"


class _StepUI:
    def __init__(self, installer):
        self._i = installer

    @property
    def cancel(self):
        return self._i.ui.cancel

    def log(self, msg):
        self._i.ui.log(msg)

    def status(self, msg):
        self._i.ui.status(msg)

    def pip_line(self, line):
        self._i._creep()
        self._i.ui.pip_line(line)

    def subprogress(self, frac):
        self._i._emit(frac)


class Installer:
    STEP_WEIGHTS = [
        ("Checking system requirements", 1),
        ("Preparing Python environment", 3),
        ("Downloading ComfyUI", 2),
        ("Installing PyTorch", 8),
        ("Installing ComfyUI dependencies", 4),
        ("Installing ComfyUI-Manager", 1),
        ("Downloading starter models", 9),
        ("Creating launch scripts", 1),
    ]

    def __init__(self, options, sys_info, ui):
        self.options = options
        self.sys_info = sys_info
        self.ui = ui
        self._step_ui = _StepUI(self)
        self._total_w = sum(w for _, w in self.STEP_WEIGHTS)
        self._done_w = 0.0
        self._cur_w = 0.0
        self._creep_val = 0.0
        self._torch = None
        self._git = None

    def _emit(self, frac):
        frac = max(0.0, min(1.0, frac))
        self.ui.progress(min((self._done_w + self._cur_w * frac) / self._total_w, 0.999))

    def _creep(self):
        self._creep_val = min(0.95, self._creep_val + 0.004)
        self._emit(self._creep_val)

    def resolve_model(self) -> str:
        choice = self.options.model
        if choice in ("sd15", "sdxl", "none"):
            return choice
        vendor = self.sys_info.gpu_vendor
        if vendor == "apple" and self.sys_info.ram_gb >= config.AUTO_SDXL_MIN_APPLE_RAM_GB:
            return "sdxl"
        if vendor in ("nvidia", "amd", "intel") and self.sys_info.vram_gb >= config.AUTO_SDXL_MIN_VRAM_GB:
            return "sdxl"
        return "sd15"

    def plan(self) -> dict:
        model = self.resolve_model()
        torch = torch_plan(self.sys_info)
        best = self.sys_info.best_python
        if best is not None:
            python_desc = f"{best.version[0]}.{best.version[1]}.{best.version[2]} at {best.path}"
        elif self.sys_info.os == "windows":
            python_desc = f"portable Python {config.EMBED_PYTHON_VERSION} (will be downloaded)"
        else:
            python_desc = "not found"
        return {
            "install_dir": str(self.options.install_dir),
            "comfyui_dir": str(self.options.comfyui_dir),
            "python": python_desc,
            "torch": torch,
            "model": model,
            "model_label": config.MODELS[model]["label"] if model in config.MODELS else "none (skipped)",
            "manager": self.options.install_manager,
            "launch_args": launcher.build_launch_args(self.sys_info),
        }

    def run(self):
        opts = self.options
        opts.install_dir = Path(opts.install_dir)
        opts.install_dir.mkdir(parents=True, exist_ok=True)
        env = None
        for index, (name, weight) in enumerate(self.STEP_WEIGHTS):
            _check_cancel(self.ui.cancel)
            self._cur_w = weight
            self._creep_val = 0.0
            self.ui.status(f"Step {index + 1}/{len(self.STEP_WEIGHTS)}: {name}")
            self.ui.step(index, name)
            self._emit(0.0)
            try:
                env = getattr(self, f"_step_{index}")(env)
            except Cancelled:
                raise
            except Exception as err:
                self.ui.log(f"[error] {name}: {err}")
                raise
            self._done_w += weight
            self._emit(1.0)
        self.ui.progress(1.0)
        self.ui.done(True, str(launcher.script_path(opts.install_dir)))

    def _step_0(self, env):
        info = self.sys_info
        vram = f", {info.vram_gb:.1f} GB VRAM" if info.vram_mb else ""
        self.ui.log(f"OS: {info.os} | CPU cores: {info.cpu_cores} | RAM: {info.ram_gb:.1f} GB")
        self.ui.log(f"GPU: {info.gpu_name} ({info.gpu_vendor}{vram})")
        try:
            urllib.request.urlopen("https://github.com", timeout=10)
        except Exception:
            raise RuntimeError("no internet connection detected - check your network and retry.")
        self._torch = torch_plan(info)
        model = self.resolve_model()
        needed = config.BASE_DISK_GB[self._torch["mode"]] + config.DISK_HEADROOM_GB
        if model in config.MODELS:
            needed += config.MODELS[model]["size_gb"]
        free = shutil.disk_usage(self.options.install_dir).free / 1024**3
        self.ui.log(f"Disk: {free:.1f} GB free at {self.options.install_dir} (about {needed:.1f} GB needed)")
        if free < needed:
            raise RuntimeError(
                f"not enough disk space: {free:.1f} GB free, ~{needed:.1f} GB required."
                " Free up space or choose a smaller model."
            )
        return env

    def _step_1(self, env):
        return ensure_env(self.options.install_dir, self.sys_info, self._step_ui)

    def _step_2(self, env):
        self.ui.log("Downloading latest ComfyUI from GitHub...")
        download_and_extract_zip(
            config.COMFYUI_ZIP_URL,
            self.options.comfyui_dir,
            progress=lambda d, t, s: self._emit(d / t if t else 0.0),
            cancel=self.ui.cancel,
            log=self.ui.log,
            workdir=self.options.install_dir,
        )
        self.ui.log(f"ComfyUI extracted to {self.options.comfyui_dir}")
        return env

    def _step_3(self, env):
        plan = self._torch
        self.ui.log(f"Installing {plan['label']} (this can take several minutes)...")
        if plan["note"]:
            self.ui.log(plan["note"])
        wheel = self._fast_torch_wheel(env, plan)
        if wheel is not None:
            args = [str(wheel)] + [p for p in plan["packages"] if p != "torch"]
        else:
            args = list(plan["packages"])
        if plan["index"]:
            args += ["--index-url", plan["index"]]
        pip_install(env.python, args, self._step_ui)
        if wheel is not None:
            wheel.unlink(missing_ok=True)
            try:
                wheel.parent.rmdir()
            except OSError:
                pass
        self.ui.log(f"{plan['label']} installed.")
        return env

    def _fast_torch_wheel(self, env, plan):
        index = plan.get("index") or ""
        if not index.startswith("https://download.pytorch.org") or "torch" not in plan["packages"]:
            return None
        try:
            found = torch_wheel(index, env.python)
        except Exception:
            return None
        if found is None:
            return None
        url, fname = found
        dest = self.options.install_dir / "wheels" / fname
        try:
            if not dest.is_file():
                self.ui.log(f"Fetching {fname} with parallel connections...")
                download(
                    url,
                    dest,
                    progress=self._download_status({"filename": fname}),
                    cancel=self.ui.cancel,
                    log=self.ui.log,
                )
            return dest if dest.is_file() else None
        except Cancelled:
            raise
        except Exception:
            return None

    def _step_4(self, env):
        req = self.options.comfyui_dir / "requirements.txt"
        if not req.is_file():
            raise RuntimeError("requirements.txt not found in the ComfyUI folder.")
        self.ui.log("Installing ComfyUI dependencies...")
        pip_install(env.python, ["-r", str(req)], self._step_ui)
        self.ui.log("Dependencies installed.")
        return env

    def _ensure_git(self):
        if shutil.which("git"):
            self.ui.log("git found on PATH.")
            return None
        dest = self.options.install_dir / "git"
        git_exe = dest / "cmd" / "git.exe"
        if git_exe.is_file():
            self.ui.log(f"Portable git found at {dest}.")
            return git_exe
        zip_path = self.options.install_dir / "mingit.zip"
        self.ui.log("Downloading portable git (needed by ComfyUI-Manager)...")
        try:
            download(
                config.MINGIT_URL,
                zip_path,
                progress=lambda d, t, s: self._emit(d / t if t else 0.0),
                cancel=self.ui.cancel,
                log=self.ui.log,
            )
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(dest)
            zip_path.unlink(missing_ok=True)
        except Cancelled:
            raise
        except Exception as err:
            self.ui.log(f"Portable git unavailable ({err}) - ComfyUI-Manager may not update nodes.")
            return None
        if git_exe.is_file():
            self.ui.log(f"Portable git ready at {dest}.")
            return git_exe
        return None

    def _step_5(self, env):
        if not self.options.install_manager:
            self.ui.log("Skipping ComfyUI-Manager (disabled).")
            return env
        self._git = self._ensure_git()
        dest = self.options.comfyui_dir / "custom_nodes" / "ComfyUI-Manager"
        self.ui.log("Installing ComfyUI-Manager...")
        download_and_extract_zip(
            config.COMFYUI_MANAGER_ZIP_URL,
            dest,
            progress=lambda d, t, s: self._emit(d / t if t else 0.0),
            cancel=self.ui.cancel,
            log=self.ui.log,
            workdir=self.options.install_dir,
        )
        self.ui.log("ComfyUI-Manager installed.")
        return env

    def _step_6(self, env):
        model = self.resolve_model()
        if model == "none":
            self.ui.log("Skipping model downloads.")
            return env
        items = [config.MODELS[model]]
        if model == "sdxl":
            items.append(config.SDXL_VAE)
        for item in items:
            dest = self.options.comfyui_dir / "models" / item["subdir"] / item["filename"]
            if dest.is_file() and dest.stat().st_size > 0:
                self.ui.log(f"{item['filename']} already exists - skipping download.")
                continue
            self.ui.log(f"Downloading {item['label']}...")
            download(item["url"], dest, progress=self._download_status(item), cancel=self.ui.cancel, log=self.ui.log)
            self.ui.log(f"Saved {item['filename']} to models/{item['subdir']}.")
        return env

    def _download_status(self, item):
        def cb(done, total, speed):
            self._emit(done / total if total else 0.0)
            if total:
                self.ui.status(
                    f"Downloading {item['filename']}: "
                    f"{done / 1024**3:.2f} / {total / 1024**3:.2f} GB ({speed / 1024**2:.1f} MB/s)"
                )

        return cb

    def _step_7(self, env):
        model = self.resolve_model()
        script = launcher.generate_scripts(
            self.options.install_dir,
            self.options.comfyui_dir,
            env,
            self.sys_info,
            self.options.desktop_shortcut,
            self.ui,
        )
        info = {
            "app": config.APP_NAME,
            "version": config.APP_VERSION,
            "created": datetime.now().isoformat(timespec="seconds"),
            "os": self.sys_info.os,
            "gpu_vendor": self.sys_info.gpu_vendor,
            "gpu_name": self.sys_info.gpu_name,
            "vram_mb": self.sys_info.vram_mb,
            "torch": self._torch["label"],
            "model": model,
            "python": str(env.python),
            "comfyui_dir": str(self.options.comfyui_dir),
            "git": str(self._git) if self._git else None,
            "launch_args": launcher.build_launch_args(self.sys_info),
            "launch_script": str(script),
        }
        (self.options.install_dir / "install_info.json").write_text(
            json.dumps(info, indent=2), encoding="utf-8"
        )
        self.ui.log("Installation complete!")
        self.ui.log(f"Launch ComfyUI with: {script}")
        return env
