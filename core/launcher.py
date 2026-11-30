"""Launch script generation and ComfyUI argument tuning per hardware."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import config


def build_launch_args(sys_info):
    args = ["--auto-launch"]
    vendor = sys_info.gpu_vendor
    if vendor == "nvidia":
        if sys_info.vram_mb and sys_info.vram_gb < config.NO_VRAM_GB:
            args.append("--novram")
        elif sys_info.vram_mb and sys_info.vram_gb < config.LOW_VRAM_GB:
            args.append("--lowvram")
    elif vendor in ("amd", "intel"):
        args.append("--directml")
    elif vendor == "apple":
        pass
    else:
        args.append("--cpu")
    return args


def script_path(install_dir) -> Path:
    return Path(install_dir) / ("run_comfyui.bat" if os.name == "nt" else "run_comfyui.sh")


def _desktop_shortcut(script: Path, icon: Path) -> bool:
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
        "[Environment]::GetFolderPath('Desktop')+'\\ComfyUI.lnk');"
        f"$s.TargetPath='{script}';"
        f"$s.WorkingDirectory='{script.parent}';"
        f"$s.IconLocation='{icon}';"
        "$s.Save()"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30
        )
        return res.returncode == 0
    except Exception:
        return False


def generate_scripts(install_dir, comfyui_dir, env, sys_info, desktop_shortcut, ui) -> Path:
    install_dir = Path(install_dir)
    comfyui_dir = Path(comfyui_dir)
    args = build_launch_args(sys_info)
    args_text = " ".join(args)

    if os.name == "nt":
        script = install_dir / "run_comfyui.bat"
        lines = [
            "@echo off",
            "title ComfyUI",
            f'cd /d "{comfyui_dir}"',
        ]
        git_exe = install_dir / "git" / "cmd" / "git.exe"
        if git_exe.is_file():
            lines.append(f'set "GIT_PYTHON_GIT_EXECUTABLE={git_exe}"')
            lines.append(f'set "PATH={git_exe.parent};%PATH%"')
        lines += [
            f'"{env.python}" main.py {args_text}',
            "echo.",
            "echo ComfyUI stopped.",
            "pause",
        ]
        body = "\n".join(lines)
        script.write_bytes(body.replace("\n", "\r\n").encode("utf-8"))

        uninstall = install_dir / "uninstall.bat"
        ubody = "\n".join(
            [
                "@echo off",
                "echo This will delete the entire installation folder (including models):",
                f"echo   {install_dir}",
                "echo.",
                "set /p CONFIRM=Type YES to continue: ",
                'if /I not "%CONFIRM%"=="YES" exit /b',
                'echo Removing... & (goto) 2>nul & rmdir /s /q "%~dp0"',
            ]
        )
        uninstall.write_bytes(ubody.replace("\n", "\r\n").encode("utf-8"))

        if desktop_shortcut:
            if _desktop_shortcut(script, env.python):
                ui.log("Desktop shortcut created.")
            else:
                ui.log("Could not create desktop shortcut (skipped).")
    else:
        script = install_dir / "run_comfyui.sh"
        script.write_text(
            f'#!/usr/bin/env bash\ncd "{comfyui_dir}"\nexec "{env.python}" main.py {args_text}\n',
            encoding="utf-8",
        )
        os.chmod(script, 0o755)
        uninstall = install_dir / "uninstall.sh"
        uninstall.write_text(
            "#!/usr/bin/env bash\n"
            f'read -p "Delete \'{install_dir}\' (includes models)? [y/N] " a\n'
            f'[ "$a" = "y" ] && rm -rf "{install_dir}"\n',
            encoding="utf-8",
        )
        os.chmod(uninstall, 0o755)

    return script


def launch(script) -> None:
    script = Path(script)
    if os.name == "nt":
        os.startfile(str(script))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-a", "Terminal", str(script)])
    else:
        subprocess.Popen(["bash", str(script)], cwd=str(script.parent))
