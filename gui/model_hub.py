"""Model Hub: curated extra models downloadable with one click."""

from __future__ import annotations

import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from core import config, model_scan
from core.downloader import download
from . import theme
from .widgets import MagicProgress, Tooltip


def _fmt_size(n):
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB"


class ModelHubDialog:
    def __init__(self, parent, comfyui_dir, vram_gb, app_log, on_models_changed=None):
        self.comfyui_dir = comfyui_dir
        self.vram_gb = vram_gb or 0.0
        self.app_log = app_log
        self.on_models_changed = on_models_changed
        self.q = queue.Queue()
        self.downloading = False
        self.cancel = threading.Event()

        self.top = tk.Toplevel(parent)
        self.top.title("Model Hub")
        self.top.configure(bg=theme.BG)
        self.top.geometry("680x600")
        self.top.transient(parent)
        self.top.grab_set()
        self.top.protocol("WM_DELETE_WINDOW", self._close)

        header = ttk.Frame(self.top, padding=(18, 14, 18, 4))
        header.pack(fill="x")
        ttk.Label(header, text="🧩 Model Hub", style="Title2.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Pick extra models - they download straight into ComfyUI and appear right away.",
            style="Muted.TLabel",
        ).pack(anchor="w")
        ttk.Button(header, text="🔍  Scan my PC", style="Ghost.TButton", command=self._open_scan).pack(side="right")

        list_wrap = ttk.Frame(self.top, padding=(18, 4, 18, 4))
        list_wrap.pack(fill="both", expand=True)
        self.rows = {}
        for entry in config.MODEL_HUB:
            self._build_row(list_wrap, entry)

        progress = ttk.Frame(self.top, padding=(18, 2, 18, 2))
        progress.pack(fill="x")
        self.bar = MagicProgress(progress, height=12)
        self.bar.pack(fill="x")
        self.status_var = tk.StringVar(value="")
        ttk.Label(progress, textvariable=self.status_var, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        self.log_box = ScrolledText(
            self.top, wrap="word", state="disabled", font=theme.mono(8), bg=theme.FIELD, fg=theme.MUTED,
            insertbackground=theme.FG, relief="flat", borderwidth=0, height=5,
        )
        self.log_box.pack(fill="x", padx=18, pady=(4, 0))
        self.log_box.vbar.configure(
            background=theme.PANEL, troughcolor=theme.FIELD, activebackground=theme.HOVER,
            borderwidth=0, relief="flat",
        )
        self.log_box.tag_configure("err", foreground=theme.RED)
        self.log_box.tag_configure("ok", foreground=theme.GREEN)

        foot = ttk.Frame(self.top, padding=(18, 8, 18, 14))
        foot.pack(fill="x")
        self.total_var = tk.StringVar(value="")
        ttk.Label(foot, textvariable=self.total_var, style="Muted.TLabel").pack(side="left")
        self.close_btn = ttk.Button(foot, text="Close", style="Ghost.TButton", command=self._close)
        self.close_btn.pack(side="right")
        self.download_btn = ttk.Button(foot, text="⬇  Download selected", style="Accent.TButton", command=self._start)
        self.download_btn.pack(side="right", padx=(0, 8))

        self._update_total()
        self._poll()

    def _open_scan(self):
        ScanDialog(self.top, self.comfyui_dir, self.app_log, self.on_models_changed)

    def _installed(self, entry):
        for f in entry["files"]:
            dest = self.comfyui_dir / "models" / f["subdir"] / f["filename"]
            if not dest.is_file() or dest.stat().st_size == 0:
                return False
        return True

    def _build_row(self, parent, entry):
        row = ttk.Frame(parent, style="Panel.TFrame", padding=(10, 6))
        row.pack(fill="x", pady=3)
        var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, variable=var, style="Panel.TCheckbutton", command=self._update_total).pack(side="left")
        ttk.Label(row, text=entry["name"], style="Panel.TLabel", font=theme.text(10, "bold")).pack(
            side="left", padx=(8, 6)
        )
        ttk.Label(row, text=entry["desc"], style="PanelMuted.TLabel").pack(side="left", padx=(0, 8))
        status = ttk.Label(row, text="", style="PanelMuted.TLabel")
        status.pack(side="right", padx=(10, 0))
        ttk.Label(row, text=f"~{entry['size_gb']:.1f} GB", style="PanelMuted.TLabel").pack(side="right", padx=(8, 0))
        if entry["min_vram_gb"] > 0 and self.vram_gb and self.vram_gb < entry["min_vram_gb"]:
            ttk.Label(row, text=f"⚠ wants {entry['min_vram_gb']:.0f} GB+ VRAM", style="Warn.TLabel").pack(
                side="right", padx=(8, 0)
            )
        else:
            ttk.Label(row, text="✓ fits your GPU", style="Ok.TLabel").pack(side="right", padx=(8, 0))
        self.rows[entry["key"]] = {"entry": entry, "var": var, "status": status}
        if self._installed(entry):
            status.configure(text="✓ installed", foreground=theme.GREEN)

    def _update_total(self):
        total = 0.0
        for row in self.rows.values():
            if row["var"].get() and not self._installed(row["entry"]):
                total += row["entry"]["size_gb"]
        self.total_var.set(f"Selected: ~{total:.1f} GB" if total > 0 else "")

    def _mini_log(self, msg, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n", tag or ())
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _start(self):
        if self.downloading:
            return
        entries = [r["entry"] for r in self.rows.values() if r["var"].get() and not self._installed(r["entry"])]
        if not entries:
            self.status_var.set("Nothing new selected - tick a model first.")
            return
        self.downloading = True
        self.cancel.clear()
        self.download_btn.configure(state="disabled")
        self.bar.reset()
        self.bar.set_active(True)
        threading.Thread(target=self._worker, args=(entries,), daemon=True).start()

    def _worker(self, entries):
        try:
            for entry in entries:
                if self.cancel.is_set():
                    break
                self.q.put(("row", entry["key"], "⏳ downloading…", ""))
                ok = True
                for f in entry["files"]:
                    if self.cancel.is_set():
                        ok = False
                        break
                    dest = self.comfyui_dir / "models" / f["subdir"] / f["filename"]
                    if dest.is_file() and dest.stat().st_size > 0:
                        continue
                    try:
                        download(
                            f["url"],
                            dest,
                            progress=self._progress_cb(f),
                            cancel=self.cancel,
                            log=lambda m: self.q.put(("log", m, None)),
                        )
                    except Exception as err:
                        self.q.put(("log", f"[error] {f['filename']}: {err}", "err"))
                        ok = False
                        break
                if self.cancel.is_set():
                    self.q.put(("row", entry["key"], "", ""))
                    break
                done_now = self._installed(entry)
                self.q.put(("row", entry["key"], "✓ installed" if ok and done_now else "✗ failed", "ok" if ok and done_now else "err"))
                self.app_log(f"Model Hub: {entry['name']} " + ("installed." if ok and done_now else "download failed."))
            self.q.put(("done",))
        except Exception as err:
            self.q.put(("log", f"[error] {err}", "err"))
            self.q.put(("done",))

    def _progress_cb(self, f):
        def cb(done, total, speed):
            if total:
                self.q.put(
                    (
                        "prog",
                        done / total,
                        f"Downloading {f['filename']}: {done / 1024**3:.2f} / {total / 1024**3:.2f} GB ({speed / 1024**2:.1f} MB/s)",
                    )
                )

        return cb

    def _poll(self):
        if not self.top.winfo_exists():
            return
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.top.after(80, self._poll)

    def _handle(self, event):
        kind = event[0]
        if kind == "row":
            _, key, text, tone = event
            row = self.rows.get(key)
            if row is not None:
                color = {"ok": theme.GREEN, "err": theme.RED}.get(tone, theme.MUTED)
                row["status"].configure(text=text, foreground=color)
        elif kind == "prog":
            self.bar.set(event[1])
            self.status_var.set(event[2])
        elif kind == "log":
            self._mini_log(event[1], event[2])
        elif kind == "done":
            self.downloading = False
            self.bar.set_active(False)
            self.bar.finish()
            self.download_btn.configure(state="normal")
            self.status_var.set("Downloads finished." if not self.cancel.is_set() else "Cancelled.")
            self._update_total()

    def _close(self):
        if self.downloading:
            if not messagebox.askyesno("Model Hub", "Downloads are running. Cancel and close?"):
                return
            self.cancel.set()
        self.top.grab_release()
        self.top.destroy()


class ScanDialog:
    def __init__(self, parent, comfyui_dir, app_log, on_models_changed=None):
        self.comfyui_dir = Path(comfyui_dir)
        self.app_log = app_log
        self.on_models_changed = on_models_changed
        self.q = queue.Queue()
        self.busy = False
        self.extra_roots = []
        self.rows = []

        self.top = tk.Toplevel(parent)
        self.top.title("Models on your PC")
        self.top.configure(bg=theme.BG)
        self.top.geometry("740x560")
        self.top.transient(parent)

        header = ttk.Frame(self.top, padding=(18, 14, 18, 4))
        header.pack(fill="x")
        ttk.Label(header, text="🔍 Models already on your PC", style="Title2.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Model files found on this PC - import them so the Create tab and ComfyUI can use them.",
            style="Muted.TLabel",
        ).pack(anchor="w")

        bar = ttk.Frame(self.top, padding=(18, 6, 18, 4))
        bar.pack(fill="x")
        self.status_var = tk.StringVar(value="Scanning your PC…")
        ttk.Label(bar, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="📁  Add folder", style="Ghost.TButton", command=self._add_folder).pack(side="right")
        self.rescan_btn = ttk.Button(bar, text="⟳  Rescan", style="Ghost.TButton", command=self._scan)
        self.rescan_btn.pack(side="right", padx=(0, 8))

        list_wrap = ttk.Frame(self.top, padding=(18, 4, 18, 4))
        list_wrap.pack(fill="both", expand=True)
        self.list_canvas = tk.Canvas(list_wrap, bg=theme.BG, highlightthickness=0)
        self.list_scroll = ttk.Scrollbar(list_wrap, command=self.list_canvas.yview)
        self.list_canvas.configure(yscrollcommand=self.list_scroll.set)
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.list_scroll.pack(side="right", fill="y")
        self.rows_frame = ttk.Frame(self.list_canvas)
        self._win = self.list_canvas.create_window((0, 0), window=self.rows_frame, anchor="nw")
        self.rows_frame.bind(
            "<Configure>", lambda e: self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all"))
        )
        self.list_canvas.bind("<Configure>", lambda e: self.list_canvas.itemconfigure(self._win, width=e.width))
        self.list_canvas.bind("<Enter>", lambda e: self.list_canvas.bind_all("<MouseWheel>", self._wheel))
        self.list_canvas.bind("<Leave>", lambda e: self.list_canvas.unbind_all("<MouseWheel>"))

        foot = ttk.Frame(self.top, padding=(18, 6, 18, 14))
        foot.pack(fill="x")
        self.import_btn = ttk.Button(
            foot, text="⬇  Import selected", style="Accent.TButton", command=self._import_selected, state="disabled"
        )
        self.import_btn.pack(side="right")
        ttk.Button(foot, text="Close", style="Ghost.TButton", command=self._close).pack(side="right", padx=(0, 8))

        self._scan()
        self._poll()

    def _wheel(self, event):
        self.list_canvas.yview_scroll(-1 * (event.delta // 120), "units")

    def _close(self):
        self.top.destroy()

    def _add_folder(self):
        folder = filedialog.askdirectory(title="Choose a folder to scan for models")
        if folder:
            self.extra_roots.append(folder)
            self._scan()

    def _scan(self):
        if self.busy:
            return
        self.busy = True
        self.rescan_btn.configure(state="disabled")
        self.import_btn.configure(state="disabled")
        self.status_var.set("Scanning your PC…")
        for w in self.rows_frame.winfo_children():
            w.destroy()
        self.rows = []
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        try:
            results = model_scan.scan(self.extra_roots)
        except Exception:
            results = []
        self.q.put(("scanned", results))

    def _build_rows(self, results):
        comfy_names = model_scan.comfy_model_files(self.comfyui_dir)
        models_root = (self.comfyui_dir / "models").resolve()
        for model in results:
            p = Path(model["path"])
            try:
                under = models_root in p.resolve().parents
            except OSError:
                under = False
            in_comfy = under or p.name.lower() in comfy_names
            row = ttk.Frame(self.rows_frame, style="Panel.TFrame", padding=(10, 6))
            row.pack(fill="x", pady=3)
            var = tk.BooleanVar(value=not in_comfy)
            cb = ttk.Checkbutton(row, variable=var, style="Panel.TCheckbutton", command=self._update_import_btn)
            cb.pack(side="left")
            if in_comfy:
                cb.configure(state="disabled")
            name_lbl = ttk.Label(row, text=model["name"], style="Panel.TLabel", font=theme.text(10, "bold"))
            name_lbl.pack(side="left", padx=(8, 6))
            Tooltip(name_lbl, model["path"])
            ttk.Label(row, text=_fmt_size(model["size"]), style="PanelMuted.TLabel").pack(side="left", padx=(0, 8))
            status = ttk.Label(row, text="✓ already in ComfyUI" if in_comfy else "", style="PanelMuted.TLabel")
            if in_comfy:
                status.configure(foreground=theme.GREEN)
            status.pack(side="right", padx=(10, 0))
            cat = model["category"] if model["category"] in model_scan.CATEGORIES else "checkpoints"
            cat_var = tk.StringVar(value=cat)
            ttk.Combobox(
                row, textvariable=cat_var, state="readonly", values=list(model_scan.CATEGORIES), width=15
            ).pack(side="right", padx=(8, 0))
            self.rows.append({"model": model, "var": var, "status": status, "cat": cat_var, "in_comfy": in_comfy})
        n = len(results)
        self.status_var.set(
            f"Found {n} model file{'s' if n != 1 else ''} on your PC"
            if n
            else "No model files found - try 'Add folder' to scan another location"
        )
        self.busy = False
        self.rescan_btn.configure(state="normal")
        self._update_import_btn()

    def _update_import_btn(self):
        pickable = any(r["var"].get() and not r["in_comfy"] for r in self.rows)
        self.import_btn.configure(state="normal" if pickable and not self.busy else "disabled")

    def _import_selected(self):
        if self.busy:
            return
        picks = [(r, r["cat"].get()) for r in self.rows if r["var"].get() and not r["in_comfy"]]
        if not picks:
            return
        self.busy = True
        self.import_btn.configure(state="disabled")
        self.rescan_btn.configure(state="disabled")
        self.status_var.set("Importing - copying model files into ComfyUI…")
        threading.Thread(target=self._import_worker, args=(picks,), daemon=True).start()

    def _import_worker(self, picks):
        changed = False
        for row, cat in picks:
            model = row["model"]
            dest = self.comfyui_dir / "models" / cat / model["name"]
            self.q.put(("row_status", row, "⏳ importing…", theme.MUTED))
            try:
                if dest.is_file() and dest.stat().st_size == model["size"]:
                    self.q.put(("row_status", row, "✓ in ComfyUI", theme.GREEN))
                    changed = True
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(model["path"], dest)
                self.q.put(("row_status", row, "✓ imported", theme.GREEN))
                self.app_log(f"Model Hub: imported {model['name']} → models/{cat}")
                changed = True
            except Exception as err:
                self.q.put(("row_status", row, "✗ failed", theme.RED))
                self.app_log(f"Model Hub: import failed for {model['name']}: {err}")
        self.q.put(("import_done", changed))

    def _poll(self):
        if not self.top.winfo_exists():
            return
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.top.after(80, self._poll)

    def _handle(self, event):
        kind = event[0]
        if kind == "scanned":
            self._build_rows(event[1])
        elif kind == "row_status":
            _, row, text, color = event
            row["status"].configure(text=text, foreground=color)
        elif kind == "import_done":
            self.busy = False
            self.rescan_btn.configure(state="normal")
            self._update_import_btn()
            if event[1]:
                self.status_var.set("Import finished - your models are ready in the Create tab ✨")
                if self.on_models_changed is not None:
                    try:
                        self.on_models_changed()
                    except Exception:
                        pass
            else:
                self.status_var.set("Import finished.")
