"""ComfyUI One-Click Setup - GUI and CLI entry point."""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

from core import config
from core.detect import detect_system
from core.downloader import Cancelled
from core.launcher import launch as launch_comfyui
from core.launcher import script_path
from core.pipeline import InstallOptions, Installer
from core.python_env import torch_plan

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText
except ImportError:
    tk = None

if tk is not None:
    from gui import theme
    from gui.create_tab import CreateTab
    from gui.model_hub import ModelHubDialog
    from gui.widgets import AuroraHero, Card, MagicProgress, StepRail

MODEL_LABELS = [
    ("Auto - recommended for my PC", "auto"),
    ("Stable Diffusion 1.5 (fp16, ~2.1 GB)", "sd15"),
    ("Stable Diffusion XL Base 1.0 (~6.9 GB)", "sdxl"),
    ("Skip - I will add models myself", "none"),
]
RAIL_STEPS = ["System", "Python", "ComfyUI", "PyTorch", "Deps", "Manager", "Models", "Launch"]
PIP_LOG_PREFIXES = (
    "Collecting ",
    "Downloading ",
    "Installing collected",
    "Successfully installed",
    "ERROR",
    "WARNING: Retrying",
)


class QueuedUI:
    def __init__(self, q):
        self.q = q
        self.cancel = threading.Event()

    def log(self, msg):
        self.q.put(("log", str(msg)))

    def status(self, msg):
        self.q.put(("status", str(msg)))

    def progress(self, frac):
        self.q.put(("progress", float(frac)))

    def pip_line(self, line):
        self.q.put(("pip", str(line)))

    def subprogress(self, frac):
        self.progress(frac)

    def step(self, index, name):
        self.q.put(("step", int(index), str(name)))

    def done(self, ok, msg):
        self.q.put(("done", bool(ok), str(msg)))


class ConsoleUI:
    def __init__(self):
        self.cancel = threading.Event()
        self._bar = -1

    def _newline(self):
        if self._bar >= 0:
            sys.stdout.write("\n")
            sys.stdout.flush()
            self._bar = -1

    def log(self, msg):
        self._newline()
        print(msg, flush=True)

    def status(self, msg):
        pass

    def pip_line(self, line):
        self._newline()
        print("  " + line, flush=True)

    def progress(self, frac):
        pct = int(max(0.0, min(1.0, frac)) * 100)
        if pct != self._bar:
            self._bar = pct
            sys.stdout.write(f"\r[{'#' * (pct // 5)}{'.' * (20 - pct // 5)}] {pct:3d}%")
            sys.stdout.flush()

    def subprogress(self, frac):
        self.progress(frac)

    def step(self, index, name):
        self._newline()
        print(f"--- [{index + 1}] {name}", flush=True)

    def done(self, ok, msg):
        self._newline()
        print("Done." if ok else f"Failed: {msg}", flush=True)


class App:
    def __init__(self, root, args=None):
        self.root = root
        self.args = args
        self.q = queue.Queue()
        self.sys_info = None
        self.installing = False
        self._current_ui = None
        self.create_page = None

        root.title(config.APP_NAME)
        root.geometry("980x920")
        root.minsize(860, 800)
        root.configure(bg=theme.BG)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        theme.enable_dark_titlebar(root)
        theme.apply_window_icon(root)

        self._style()
        self._build()
        self._poll()
        threading.Thread(target=self._detect_worker, daemon=True).start()

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=theme.BG, foreground=theme.FG, font=theme.text(10))
        style.configure("TFrame", background=theme.BG)
        style.configure("Panel.TFrame", background=theme.PANEL)
        style.configure("Card.TFrame", background=theme.CARD)
        style.configure("TLabel", background=theme.BG, foreground=theme.FG)
        style.configure("Title.TLabel", font=theme.display(17, "bold"))
        style.configure("Title2.TLabel", font=theme.display(13, "bold"))
        style.configure("Muted.TLabel", foreground=theme.MUTED)
        style.configure("Faint.TLabel", foreground=theme.FAINT)
        style.configure("Card.TLabel", background=theme.CARD, foreground=theme.FG)
        style.configure("CardMuted.TLabel", background=theme.CARD, foreground=theme.MUTED)
        style.configure("CardHead.TLabel", background=theme.CARD, foreground=theme.FAINT, font=theme.text(9, "bold"))
        style.configure("Panel.TLabel", background=theme.PANEL, foreground=theme.FG)
        style.configure("PanelMuted.TLabel", background=theme.PANEL, foreground=theme.MUTED)
        style.configure("Ok.TLabel", background=theme.PANEL, foreground=theme.GREEN)
        style.configure("Warn.TLabel", background=theme.PANEL, foreground=theme.GOLD)
        style.configure(
            "Accent.TButton",
            background=theme.ACCENT,
            foreground=theme.INK,
            font=theme.text(10, "bold"),
            padding=(18, 10),
            borderwidth=0,
            focusthickness=2,
            focuscolor=theme.ACCENT_BRIGHT,
        )
        style.map(
            "Accent.TButton",
            background=[("pressed", theme.ACCENT_DEEP), ("active", theme.ACCENT_DEEP), ("disabled", theme.BORDER)],
            foreground=[("disabled", theme.FAINT)],
        )
        style.configure(
            "Ghost.TButton", background=theme.PANEL, foreground=theme.FG, padding=(12, 9), borderwidth=0,
            focusthickness=2, focuscolor=theme.ACCENT_BRIGHT,
        )
        style.map(
            "Ghost.TButton",
            background=[("pressed", theme.HOVER), ("active", theme.HOVER), ("disabled", theme.BG)],
            foreground=[("disabled", theme.FAINT)],
        )
        style.configure(
            "TEntry",
            fieldbackground=theme.FIELD, foreground=theme.FG, insertcolor=theme.FG,
            bordercolor=theme.BORDER, lightcolor=theme.BORDER, darkcolor=theme.BORDER,
        )
        style.configure(
            "TCombobox",
            fieldbackground=theme.FIELD, background=theme.PANEL, foreground=theme.FG, arrowcolor=theme.FG,
            bordercolor=theme.BORDER, lightcolor=theme.BORDER, darkcolor=theme.BORDER,
        )
        style.map("TEntry", bordercolor=[("focus", theme.ACCENT_BRIGHT)], lightcolor=[("focus", theme.ACCENT_BRIGHT)])
        style.map("TCombobox", bordercolor=[("focus", theme.ACCENT_BRIGHT)], lightcolor=[("focus", theme.ACCENT_BRIGHT)])
        style.configure("TCheckbutton", background=theme.BG, foreground=theme.FG)
        style.map("TCheckbutton", indicatorcolor=[("selected", theme.ACCENT_BRIGHT)])
        style.configure("Card.TCheckbutton", background=theme.CARD, foreground=theme.FG)
        style.map("Card.TCheckbutton", background=[("active", theme.CARD)])
        style.configure("Panel.TCheckbutton", background=theme.PANEL, foreground=theme.FG)
        style.map("Panel.TCheckbutton", background=[("active", theme.PANEL)])
        style.configure(
            "TScrollbar", background=theme.PANEL, troughcolor=theme.BG, bordercolor=theme.BG,
            lightcolor=theme.PANEL, darkcolor=theme.PANEL, arrowcolor=theme.MUTED,
            borderwidth=0, relief="flat",
        )
        style.map("TScrollbar", background=[("pressed", theme.HOVER), ("active", theme.HOVER)])
        self.root.option_add("*TCombobox*Listbox*Background", theme.FIELD)
        self.root.option_add("*TCombobox*Listbox*Foreground", theme.FG)
        self.root.option_add("*TCombobox*Listbox*SelectBackground", theme.ACCENT)
        self.root.option_add("*TCombobox*Listbox*SelectForeground", theme.INK)

    def _build(self):
        self.hero = AuroraHero(
            self.root,
            "✨  ComfyUI One-Click Setup",
            "ComfyUI conjured onto your PC automatically - then generate images and videos right here ✨",
            version=f"v{config.APP_VERSION}",
        )
        self.hero.pack(fill="x")

        nav = ttk.Frame(self.root, style="TFrame")
        nav.pack(fill="x", padx=20, pady=(10, 0))
        self.nav_setup = ttk.Button(
            nav, text="🧙  Setup", style="Accent.TButton", command=lambda: self._show_page("setup")
        )
        self.nav_setup.pack(side="left")
        self.nav_create = ttk.Button(
            nav, text="✨  Create", style="Ghost.TButton", command=lambda: self._show_page("create")
        )
        self.nav_create.pack(side="left", padx=(8, 0))

        self.setup_page = ttk.Frame(self.root, style="TFrame")
        self.setup_page.pack(fill="both", expand=True)

        outer = ttk.Frame(self.setup_page, padding=(20, 14, 20, 12))
        outer.pack(fill="both", expand=True)

        sys_card = Card(outer)
        sys_card.pack(fill="x")
        sys_body = sys_card.body
        head = ttk.Frame(sys_body, style="Card.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="YOUR PC", style="CardHead.TLabel").pack(side="left")
        self.detect_var = tk.StringVar(value="· detecting…")
        ttk.Label(head, textvariable=self.detect_var, style="CardMuted.TLabel").pack(side="right")

        grid = ttk.Frame(sys_body, style="Card.TFrame")
        grid.pack(fill="x", pady=(8, 2))
        self.sys_labels = {}
        rows = ["Operating system", "GPU", "VRAM", "System RAM", "CPU cores", "Python", "PyTorch build"]
        for i, row in enumerate(rows):
            ttk.Label(grid, text=row, style="CardMuted.TLabel").grid(
                row=i // 2, column=(i % 2) * 2, sticky="w", padx=(0, 16), pady=2
            )
            val = ttk.Label(grid, text="…", style="Card.TLabel")
            val.grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="w", padx=(0, 30), pady=2)
            self.sys_labels[row] = val
        grid.columnconfigure(1, weight=1)
        grid.columnconfigure(3, weight=1)
        self.plan_var = tk.StringVar(value="")
        plan_label = ttk.Label(sys_body, textvariable=self.plan_var, style="Card.TLabel", font=theme.text(10, "bold"))
        plan_label.configure(foreground=theme.ACCENT_BRIGHT)
        plan_label.pack(anchor="w", pady=(8, 0))

        set_card = Card(outer)
        set_card.pack(fill="x", pady=(12, 0))
        sb = set_card.body
        ttk.Label(sb, text="SETUP", style="CardHead.TLabel").pack(anchor="w")

        dir_row = ttk.Frame(sb, style="Card.TFrame")
        dir_row.pack(fill="x", pady=(8, 0))
        ttk.Label(dir_row, text="Install location", style="CardMuted.TLabel").pack(side="left", padx=(0, 10))
        initial_dir = str(
            Path(self.args.install_dir) if self.args and self.args.install_dir else Path.home() / "ComfyUI"
        )
        self.dir_var = tk.StringVar(value=initial_dir)
        self.dir_entry = ttk.Entry(dir_row, textvariable=self.dir_var)
        self.dir_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.browse_btn = ttk.Button(dir_row, text="📂 Browse", style="Ghost.TButton", command=self._browse)
        self.browse_btn.pack(side="left")

        model_row = ttk.Frame(sb, style="Card.TFrame")
        model_row.pack(fill="x", pady=(10, 0))
        ttk.Label(model_row, text="Starter model", style="CardMuted.TLabel").pack(side="left", padx=(0, 10))
        self.model_var = tk.StringVar(value=MODEL_LABELS[0][0])
        self.model_combo = ttk.Combobox(
            model_row, textvariable=self.model_var, values=[label for label, _ in MODEL_LABELS], state="readonly"
        )
        self.model_combo.pack(side="left", fill="x", expand=True)
        self.model_combo.bind("<<ComboboxSelected>>", lambda e: self._update_model_hint())
        self.hint_var = tk.StringVar(value="")
        ttk.Label(sb, textvariable=self.hint_var, style="CardMuted.TLabel").pack(anchor="w", pady=(6, 0))

        checks = ttk.Frame(sb, style="Card.TFrame")
        checks.pack(fill="x", pady=(8, 0))
        self.manager_var = tk.BooleanVar(value=True)
        self.manager_check = ttk.Checkbutton(
            checks, text="Install ComfyUI-Manager", variable=self.manager_var, style="Card.TCheckbutton"
        )
        self.manager_check.pack(side="left", padx=(0, 16))
        self.shortcut_var = tk.BooleanVar(value=os.name == "nt")
        self.shortcut_check = ttk.Checkbutton(
            checks, text="Desktop shortcut", variable=self.shortcut_var, style="Card.TCheckbutton"
        )
        self.shortcut_check.pack(side="left", padx=(0, 16))
        self.autolaunch_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(checks, text="Launch when finished", variable=self.autolaunch_var, style="Card.TCheckbutton").pack(
            side="left"
        )

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(16, 8))
        self.install_btn = ttk.Button(btns, text="⚡  Install ComfyUI", style="Accent.TButton", command=self._start_install)
        self.install_btn.pack(side="left")
        self.cancel_btn = ttk.Button(btns, text="✕  Cancel", style="Ghost.TButton", command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=(8, 0))
        self.launch_btn = ttk.Button(btns, text="🚀  Launch ComfyUI", style="Ghost.TButton", command=self._launch, state="disabled")
        self.launch_btn.pack(side="left", padx=(8, 0))
        self.hub_btn = ttk.Button(btns, text="🧩  Model Hub", style="Ghost.TButton", command=self._open_hub, state="disabled")
        self.hub_btn.pack(side="left", padx=(8, 0))
        self.folder_btn = ttk.Button(btns, text="📂  Folder", style="Ghost.TButton", command=self._open_folder, state="disabled")
        self.folder_btn.pack(side="left", padx=(8, 0))

        self.rail = StepRail(outer, RAIL_STEPS)
        self.rail.pack(fill="x", pady=(6, 2))
        self.bar = MagicProgress(outer, height=14)
        self.bar.pack(fill="x", pady=(6, 0))
        self.status_var = tk.StringVar(value="Detecting your system…")
        ttk.Label(outer, textvariable=self.status_var, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

        self.log_box = ScrolledText(
            outer, wrap="word", state="disabled", font=theme.mono(9), bg=theme.FIELD, fg=theme.FG,
            insertbackground=theme.FG, relief="flat", borderwidth=0, height=12,
        )
        self.log_box.pack(fill="both", expand=True, pady=(10, 0))
        self.log_box.vbar.configure(
            background=theme.PANEL, troughcolor=theme.FIELD, activebackground=theme.HOVER,
            borderwidth=0, relief="flat",
        )
        self.log_box.tag_configure("step", foreground=theme.ACCENT_BRIGHT)
        self.log_box.tag_configure("ok", foreground=theme.GREEN)
        self.log_box.tag_configure("err", foreground=theme.RED)
        self.log_box.tag_configure("warn", foreground=theme.GOLD)
        self.log_box.tag_configure("pip", foreground=theme.FAINT)

        self._log("Welcome! Everything installs into the folder you pick - no admin rights, nothing system-wide.")
        self._log("Tip: after install, open the 🧩 Model Hub to add FLUX, DreamShaper, SD Turbo, upscalers and more in one click.")

    def _log(self, msg, tag=None):
        msg = str(msg)
        if tag is None:
            if msg.startswith("==="):
                tag = "step"
            elif msg.startswith("[error]"):
                tag = "err"
            elif any(k in msg for k in ("installed", "complete", "finished", "Saved", "ready at", "Successfully")):
                tag = "ok"
            elif any(k in msg for k in ("Skipping", "already exists", "looks old", "slow", "warn")):
                tag = "warn"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _handle(self, event):
        kind = event[0]
        if kind == "sysinfo":
            self._fill_system(event[1])
        elif kind == "log":
            self._log(event[1])
        elif kind == "status":
            self.status_var.set(event[1])
        elif kind == "progress":
            self.bar.set(event[1])
        elif kind == "pip":
            self._pip(event[1])
        elif kind == "step":
            self.rail.set_current(event[1])
        elif kind == "done":
            self._install_done(event[1], event[2])

    def _pip(self, line):
        self.status_var.set(line if len(line) <= 110 else line[:107] + "…")
        if line.startswith(PIP_LOG_PREFIXES):
            self._log("  " + line, tag="pip")

    def _detect_worker(self):
        info = detect_system()
        self.q.put(("sysinfo", info))

    def _fill_system(self, info):
        self.sys_info = info
        vram = f"{info.vram_gb:.1f} GB" if info.vram_mb else "Unknown"
        gpu = info.gpu_name if info.gpu_vendor == "unknown" else f"{info.gpu_name} ({info.gpu_vendor})"
        best = info.best_python
        if best is not None:
            py = f"{best.version[0]}.{best.version[1]}.{best.version[2]} (system)"
        elif info.os == "windows":
            py = f"None - portable {config.EMBED_PYTHON_VERSION} auto-downloaded"
        else:
            py = "Not found"
        values = {
            "Operating system": {"windows": "Windows", "mac": "macOS", "linux": "Linux"}.get(info.os, info.os),
            "GPU": gpu,
            "VRAM": vram,
            "System RAM": f"{info.ram_gb:.1f} GB" if info.ram_gb else "Unknown",
            "CPU cores": str(info.cpu_cores) if info.cpu_cores else "Unknown",
            "Python": py,
            "PyTorch build": torch_plan(info)["label"],
        }
        for key, value in values.items():
            self.sys_labels[key].configure(text=value)
        self.detect_var.set("· detected ✓")
        try:
            opts = InstallOptions(install_dir=Path(self.dir_var.get()))
            model_key = Installer(opts, info, None).resolve_model()
            model_label = config.MODELS[model_key]["label"] if model_key in config.MODELS else "no model"
            self.plan_var.set(f"⚡ Tuned for your PC: {torch_plan(info)['label']} · {model_label}")
        except Exception:
            pass
        self.status_var.set("Ready when you are - press Install.")
        self._update_model_hint()
        self._check_existing()

    def _update_model_hint(self):
        model = dict(MODEL_LABELS).get(self.model_var.get(), "auto")
        vram = self.sys_info.vram_gb if self.sys_info and self.sys_info.vram_mb else 0.0
        gpu = self.sys_info.gpu_name if self.sys_info else "your GPU"
        if model == "auto":
            self.hint_var.set(f"✨ Auto picks the best model for {gpu}")
        elif model == "sdxl":
            if vram >= 8:
                self.hint_var.set("✓ Great fit for SDXL")
            elif vram >= 6:
                self.hint_var.set("✓ Fits - ComfyUI will manage VRAM for you")
            elif vram:
                self.hint_var.set(f"⚠ SDXL on {vram:.0f} GB VRAM works but is slow - SD 1.5 is smoother")
            else:
                self.hint_var.set("SDXL - the modern classic (~7 GB)")
        elif model == "sd15":
            self.hint_var.set("✓ SD 1.5 runs great on almost anything")
        else:
            self.hint_var.set("Skip - add models later via the 🧩 Model Hub")

    def _check_existing(self):
        install_dir = Path(self.dir_var.get())
        if (install_dir / "install_info.json").is_file():
            self.launch_btn.configure(state="normal")
            self.folder_btn.configure(state="normal")
            self._log("Existing installation found - Launch works, or press Install again to update.")
        if (install_dir / "ComfyUI" / "models").is_dir():
            self.hub_btn.configure(state="normal")

    def _browse(self):
        current = self.dir_var.get() or str(Path.home())
        folder = filedialog.askdirectory(initialdir=current, title="Choose install folder")
        if folder:
            self.dir_var.set(folder)
            self._check_existing()

    def _show_page(self, name):
        if name == "setup":
            if self.create_page is not None:
                self.create_page.pack_forget()
            self.setup_page.pack(fill="both", expand=True)
            self.nav_setup.configure(style="Accent.TButton")
            self.nav_create.configure(style="Ghost.TButton")
            return
        self.setup_page.pack_forget()
        if self.create_page is None:
            self.create_page = CreateTab(
                self.root,
                {
                    "get_install_dir": lambda: self.dir_var.get().strip(),
                    "sys_info": lambda: self.sys_info,
                    "log": self._log,
                    "open_hub": self._open_hub,
                },
            )
        self.create_page.pack(fill="both", expand=True)
        self.nav_create.configure(style="Accent.TButton")
        self.nav_setup.configure(style="Ghost.TButton")

    def _set_settings_state(self, state):
        self.dir_entry.configure(state=state)
        self.browse_btn.configure(state=state)
        self.model_combo.configure(state="readonly" if state == "normal" else "disabled")
        self.manager_check.configure(state=state)
        self.shortcut_check.configure(state=state)

    def _start_install(self):
        if self.installing:
            return
        raw = self.dir_var.get().strip()
        if not raw:
            messagebox.showwarning(config.APP_NAME, "Choose an install folder first.")
            return
        install_dir = Path(raw)
        model = dict(MODEL_LABELS).get(self.model_var.get(), "auto")
        manager = self.manager_var.get()
        shortcut = self.shortcut_var.get()
        self.installing = True
        self.rail.reset()
        self.bar.reset()
        self.bar.set_active(True)
        self.install_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.launch_btn.configure(state="disabled")
        self.hub_btn.configure(state="disabled")
        self.folder_btn.configure(state="disabled")
        self._set_settings_state("disabled")
        self._log(f"=== Starting installation into {install_dir} ===")
        threading.Thread(
            target=self._install_worker, args=(install_dir, model, manager, shortcut), daemon=True
        ).start()

    def _install_worker(self, install_dir, model, manager, shortcut):
        ui = QueuedUI(self.q)
        self._current_ui = ui
        opts = InstallOptions(
            install_dir=install_dir,
            model=model,
            install_manager=manager,
            desktop_shortcut=shortcut,
        )
        info = self.sys_info or detect_system()
        try:
            Installer(opts, info, ui).run()
        except Cancelled:
            ui.done(False, "cancelled")
        except Exception as err:
            ui.done(False, str(err))

    def _cancel(self):
        if self._current_ui is not None:
            self._current_ui.cancel.set()
        self.status_var.set("Cancelling... (finishing current download)")

    def _install_done(self, ok, msg):
        self.installing = False
        self._current_ui = None
        self.cancel_btn.configure(state="disabled")
        self.install_btn.configure(state="normal")
        self._set_settings_state("normal")
        self.bar.set_active(False)
        if ok:
            self.rail.finish()
            self.bar.finish()
            self.hero.celebrate()
            self.status_var.set("Done - ComfyUI is ready!")
            self.launch_btn.configure(state="normal")
            self.folder_btn.configure(state="normal")
            self.hub_btn.configure(state="normal")
            messagebox.showinfo(
                config.APP_NAME,
                "ComfyUI is installed and ready!\n\nUse the Model Hub any time to add more models.",
            )
            if self.autolaunch_var.get():
                self._launch()
        elif msg == "cancelled":
            self.rail.mark_failed()
            self.status_var.set("Cancelled - partial downloads resume where they left off.")
            self._log("Cancelled. Already-downloaded parts are kept - retrying resumes instantly.")
        else:
            self.rail.mark_failed()
            self.status_var.set("Installation failed - see the log for details.")
            messagebox.showwarning(config.APP_NAME, f"Installation failed:\n\n{msg}")

    def _launch(self):
        install_dir = Path(self.dir_var.get().strip())
        script = None
        info_file = install_dir / "install_info.json"
        if info_file.is_file():
            try:
                script = Path(json.loads(info_file.read_text(encoding="utf-8"))["launch_script"])
            except Exception:
                script = None
        if script is None or not script.is_file():
            script = script_path(install_dir)
        if not script.is_file():
            messagebox.showwarning(config.APP_NAME, "No installation found here yet - press Install first.")
            return
        self._log(f"Launching ComfyUI: {script}")
        try:
            launch_comfyui(script)
        except Exception as err:
            messagebox.showwarning(config.APP_NAME, f"Could not launch:\n{err}")

    def _open_folder(self):
        install_dir = Path(self.dir_var.get().strip())
        install_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(install_dir))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(install_dir)])
        else:
            subprocess.Popen(["xdg-open", str(install_dir)])

    def _open_hub(self):
        comfyui = Path(self.dir_var.get().strip()) / "ComfyUI"
        if not (comfyui / "models").is_dir():
            messagebox.showinfo(config.APP_NAME, "Install ComfyUI first - the Model Hub downloads into its models folder.")
            return
        vram = self.sys_info.vram_gb if self.sys_info and self.sys_info.vram_mb else 0.0
        ModelHubDialog(self.root, comfyui, vram, lambda m: self.q.put(("log", m)), self._refresh_create_models)

    def _refresh_create_models(self):
        if self.create_page is not None:
            self.create_page.refresh_models()

    def _on_close(self):
        if self.installing:
            if not messagebox.askyesno(config.APP_NAME, "An installation is running.\n\nCancel it and close anyway?"):
                return
            if self._current_ui is not None:
                self._current_ui.cancel.set()
        if self.create_page is not None:
            self.create_page.shutdown()
        self.root.destroy()


def run_cli(args) -> int:
    print(f"\n=== {config.APP_NAME} v{config.APP_VERSION} (CLI) ===\n")
    info = detect_system()
    opts = InstallOptions(
        install_dir=Path(args.install_dir) if args.install_dir else Path.home() / "ComfyUI",
        model=args.model,
        install_manager=not args.no_manager,
        desktop_shortcut=not args.no_shortcut,
    )
    ui = ConsoleUI()
    installer = Installer(opts, info, ui)
    plan = installer.plan()
    print(f"Install folder : {plan['install_dir']}")
    print(f"ComfyUI folder : {plan['comfyui_dir']}")
    print(f"Python         : {plan['python']}")
    print(f"PyTorch        : {plan['torch']['label']}")
    print(f"Starter model  : {plan['model_label']}")
    print(f"ComfyUI-Manager: {'yes' if plan['manager'] else 'no'}")
    print(f"Launch args    : {' '.join(plan['launch_args'])}\n")
    if args.dry_run:
        print("Dry run - nothing downloaded or installed.")
        return 0
    try:
        installer.run()
    except Cancelled:
        print("Cancelled.")
        return 1
    except Exception as err:
        print(f"\n[error] {err}")
        return 1
    print(f"\nAll done. Launch ComfyUI with:\n  {script_path(opts.install_dir)}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="comfyui-oneclick", description=f"{config.APP_NAME} - install ComfyUI automatically"
    )
    parser.add_argument("--cli", action="store_true", help="run in the terminal without the GUI")
    parser.add_argument("--dry-run", action="store_true", help="show the plan for this PC and exit")
    parser.add_argument("--install-dir", default=None, help="folder to install into (default: ~/ComfyUI)")
    parser.add_argument("--model", choices=["auto", "sd15", "sdxl", "none"], default="auto", help="starter model")
    parser.add_argument("--no-manager", action="store_true", help="skip ComfyUI-Manager")
    parser.add_argument("--no-shortcut", action="store_true", help="skip desktop shortcut")
    parser.add_argument("--selftest", action="store_true", help="open the GUI briefly and exit (smoke test)")
    args = parser.parse_args(argv)
    if args.cli or args.dry_run or tk is None:
        return run_cli(args)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root, args)
    if args.selftest:
        root.after(1500, root.destroy)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
