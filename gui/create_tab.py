"""Create tab: friendly in-app image and video generation via the local ComfyUI server."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from core import comfy_api, config, model_scan, workflows
from core.downloader import Cancelled, download
from . import theme
from .widgets import Card, MagicProgress, Tooltip


class CreateTab(ttk.Frame):
    def __init__(self, parent, ctx):
        super().__init__(parent, style="TFrame")
        self.ctx = ctx
        self.mode = "image"
        self.q = queue.Queue()
        self.server = None
        self.ws = None
        self.generating = False
        self._svd_cancel = None
        self._last_image = None
        self._trow = 0
        self._tcol = 0
        self._server_wait = None
        self._server_wait_shown = -1
        self._build()
        self.after(80, self._poll)
        self.after(300, self._refresh_server)

    def _build(self):
        style = ttk.Style(self)
        style.configure(
            "TSpinbox", fieldbackground=theme.FIELD, foreground=theme.FG, insertcolor=theme.FG,
            background=theme.PANEL, arrowcolor=theme.FG, bordercolor=theme.BORDER,
            lightcolor=theme.BORDER, darkcolor=theme.BORDER,
        )
        style.map("TSpinbox", bordercolor=[("focus", theme.ACCENT_BRIGHT)], lightcolor=[("focus", theme.ACCENT_BRIGHT)])
        wrap = ttk.Frame(self, padding=(20, 8, 20, 12))
        wrap.pack(fill="both", expand=True)

        bar = Card(wrap)
        bar.pack(fill="x")
        bb = bar.body
        self.server_dot = ttk.Label(bb, text="●", style="Card.TLabel", foreground=theme.FAINT)
        self.server_dot.pack(side="left")
        self.server_var = tk.StringVar(value="Server: checking…")
        ttk.Label(bb, textvariable=self.server_var, style="CardMuted.TLabel").pack(side="left", padx=(8, 0))
        ttk.Button(bb, text="Full ComfyUI ↗", style="Ghost.TButton", command=self._open_web).pack(side="right")
        self.server_btn = ttk.Button(bb, text="Start server", style="Ghost.TButton", command=self._start_server)
        self.server_btn.pack(side="right", padx=(0, 8))

        body = ttk.Frame(wrap)
        body.pack(fill="both", expand=True, pady=(12, 0))
        left = Card(body)
        left.pack(side="left", fill="y")
        lb = left.body
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))

        ttk.Label(lb, text="CREATE", style="CardHead.TLabel").pack(anchor="w")
        mode = ttk.Frame(lb, style="Card.TFrame")
        mode.pack(fill="x", pady=(8, 0))
        self.img_btn = ttk.Button(mode, text="🖼  Image", style="Accent.TButton", command=lambda: self._set_mode("image"))
        self.img_btn.pack(side="left")
        self.vid_btn = ttk.Button(mode, text="🎬  Video", style="Ghost.TButton", command=lambda: self._set_mode("video"))
        self.vid_btn.pack(side="left", padx=(8, 0))

        ttk.Label(lb, text="Describe what you want to see ✨", style="CardMuted.TLabel").pack(anchor="w", pady=(12, 0))
        self.prompt_text = tk.Text(
            lb, height=4, width=34, wrap="word", bg=theme.FIELD, fg=theme.FG,
            insertbackground=theme.FG, relief="flat", borderwidth=6,
            highlightthickness=1, highlightbackground=theme.BORDER, highlightcolor=theme.ACCENT_BRIGHT,
            font=theme.text(10), spacing1=3, spacing3=3,
        )
        self.prompt_text.pack(fill="x")
        ttk.Button(lb, text="🎲  Surprise me", style="Ghost.TButton", command=self._surprise).pack(anchor="w", pady=(6, 0))

        ttk.Label(lb, text="Avoid (negative prompt)", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 0))
        self.neg_var = tk.StringVar(value=workflows.NEGATIVE_DEFAULT)
        ttk.Entry(lb, textvariable=self.neg_var).pack(fill="x")

        ttk.Label(lb, text="Model", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 0))
        mrow = ttk.Frame(lb, style="Card.TFrame")
        mrow.pack(fill="x")
        self.model_var = tk.StringVar(value="")
        self.model_combo = ttk.Combobox(mrow, textvariable=self.model_var, state="readonly")
        self.model_combo.pack(side="left", fill="x", expand=True)
        refresh_btn = ttk.Button(mrow, text="⟳", style="Ghost.TButton", width=3, command=self._refresh_models)
        refresh_btn.pack(side="left", padx=(6, 0))
        Tooltip(refresh_btn, "Refresh the model list")

        self.img_frame = ttk.Frame(lb, style="Card.TFrame")
        ttk.Label(self.img_frame, text="Size", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 0))
        self.aspect_var = tk.StringVar(value=workflows.ASPECTS[0][0])
        ttk.Combobox(
            self.img_frame, textvariable=self.aspect_var, state="readonly", values=[a[0] for a in workflows.ASPECTS]
        ).pack(fill="x")
        ttk.Label(self.img_frame, text="Quality", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))
        self.quality_var = tk.StringVar(value=workflows.QUALITY_STEPS[1][0])
        ttk.Combobox(
            self.img_frame, textvariable=self.quality_var, state="readonly", values=[q[0] for q in workflows.QUALITY_STEPS]
        ).pack(fill="x")
        ttk.Label(self.img_frame, text="How many images", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))
        self.count_var = tk.IntVar(value=1)
        ttk.Spinbox(self.img_frame, from_=1, to=4, textvariable=self.count_var, width=5).pack(anchor="w")

        self.vid_frame = ttk.Frame(lb, style="Card.TFrame")
        ttk.Label(self.vid_frame, text="Start image (first frame)", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 0))
        vrow = ttk.Frame(self.vid_frame, style="Card.TFrame")
        vrow.pack(fill="x")
        self.vidimg_var = tk.StringVar(value="")
        ttk.Entry(vrow, textvariable=self.vidimg_var, state="readonly").pack(side="left", fill="x", expand=True)
        browse_btn = ttk.Button(vrow, text="📂", style="Ghost.TButton", width=3, command=self._pick_video_image)
        browse_btn.pack(side="left", padx=(6, 0))
        Tooltip(browse_btn, "Browse for a start image")
        ttk.Button(
            self.vid_frame, text="Use my last generated image", style="Ghost.TButton", command=self._use_last
        ).pack(anchor="w", pady=(6, 0))
        ttk.Label(self.vid_frame, text="Length", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))
        self.frames_var = tk.StringVar(value=workflows.VIDEO_FRAMES[1][0])
        ttk.Combobox(
            self.vid_frame, textvariable=self.frames_var, state="readonly", values=[f[0] for f in workflows.VIDEO_FRAMES]
        ).pack(fill="x")
        ttk.Label(self.vid_frame, text="Motion", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))
        self.motion_var = tk.StringVar(value=workflows.MOTION_LEVELS[1][0])
        ttk.Combobox(
            self.vid_frame, textvariable=self.motion_var, state="readonly", values=[m[0] for m in workflows.MOTION_LEVELS]
        ).pack(fill="x")
        ttk.Label(
            self.vid_frame, text="SVD works best at 1024×576 · 8 fps", style="CardMuted.TLabel"
        ).pack(anchor="w", pady=(6, 0))

        self.seed_label = ttk.Label(lb, text="Seed", style="CardMuted.TLabel")
        self.seed_label.pack(anchor="w", pady=(10, 0))
        srow = ttk.Frame(lb, style="Card.TFrame")
        srow.pack(fill="x")
        self.seed_random = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            srow, text="Random", variable=self.seed_random, style="Card.TCheckbutton", command=self._seed_state
        ).pack(side="left")
        self.seed_var = tk.StringVar(value=str(workflows.random_seed()))
        self.seed_entry = ttk.Entry(srow, textvariable=self.seed_var, width=12, state="disabled")
        self.seed_entry.pack(side="left", padx=(8, 0))
        self.img_frame.pack(fill="x", before=self.seed_label)

        self.gen_btn = ttk.Button(lb, text="✨  Generate image", style="Accent.TButton", command=self._generate)
        self.gen_btn.pack(fill="x", pady=(14, 0))
        self.cancel_btn = ttk.Button(lb, text="✕  Cancel", style="Ghost.TButton", command=self._cancel, state="disabled")
        self.cancel_btn.pack(fill="x", pady=(6, 0))
        ttk.Label(
            lb, text="Tip: just type what you want to see and press Generate.", style="CardMuted.TLabel"
        ).pack(anchor="w", pady=(10, 0))

        prog = Card(right)
        prog.pack(fill="x")
        pb = prog.body
        ttk.Label(pb, text="PROGRESS", style="CardHead.TLabel").pack(anchor="w")
        self.bar = MagicProgress(pb, height=14)
        self.bar.pack(fill="x", pady=(8, 0))
        self.gen_var = tk.StringVar(value="Ready to create ✨")
        ttk.Label(pb, textvariable=self.gen_var, style="CardMuted.TLabel").pack(anchor="w", pady=(6, 0))

        gal = Card(right)
        gal.pack(fill="both", expand=True, pady=(12, 0))
        gb = gal.body
        ghead = ttk.Frame(gb, style="Card.TFrame")
        ghead.pack(fill="x")
        ttk.Label(ghead, text="RESULTS", style="CardHead.TLabel").pack(side="left")
        ttk.Button(ghead, text="📂  Open outputs folder", style="Ghost.TButton", command=self._open_outputs).pack(side="right")
        self.gal_canvas = tk.Canvas(gb, bg=theme.CARD, highlightthickness=0, height=220)
        self.gal_scroll = ttk.Scrollbar(gb, command=self.gal_canvas.yview)
        self.gal_canvas.configure(yscrollcommand=self.gal_scroll.set)
        self.gal_canvas.pack(side="left", fill="both", expand=True, pady=(8, 0))
        self.gal_scroll.pack(side="right", fill="y")
        self.thumbs = tk.Frame(self.gal_canvas, bg=theme.CARD)
        self._gal_win = self.gal_canvas.create_window((0, 0), window=self.thumbs, anchor="nw")
        self.thumbs.bind("<Configure>", lambda e: self.gal_canvas.configure(scrollregion=self.gal_canvas.bbox("all")))
        self.gal_canvas.bind("<Configure>", lambda e: self.gal_canvas.itemconfigure(self._gal_win, width=e.width))
        self.gal_canvas.bind("<Enter>", lambda e: self.gal_canvas.bind_all("<MouseWheel>", self._wheel))
        self.gal_canvas.bind("<Leave>", lambda e: self.gal_canvas.unbind_all("<MouseWheel>"))
        self.empty_label = ttk.Label(
            self.thumbs, text="Your creations appear here — generate something magical ✨", style="CardMuted.TLabel"
        )
        self.empty_label.grid(row=0, column=0, padx=10, pady=10, sticky="w")

    def _wheel(self, event):
        self.gal_canvas.yview_scroll(-1 * (event.delta // 120), "units")

    def _set_mode(self, mode):
        self.mode = mode
        if mode == "image":
            self.img_btn.configure(style="Accent.TButton")
            self.vid_btn.configure(style="Ghost.TButton")
            self.vid_frame.pack_forget()
            self.img_frame.pack(fill="x", before=self.seed_label)
            self.gen_btn.configure(text="✨  Generate image")
            self.model_combo.configure(state="readonly")
        else:
            self.vid_btn.configure(style="Accent.TButton")
            self.img_btn.configure(style="Ghost.TButton")
            self.img_frame.pack_forget()
            self.vid_frame.pack(fill="x", before=self.seed_label)
            self.gen_btn.configure(text="🎬  Generate video")
            self.model_combo.configure(state="disabled")

    def _seed_state(self):
        self.seed_entry.configure(state="disabled" if self.seed_random.get() else "normal")

    def _surprise(self):
        self.prompt_text.delete("1.0", "end")
        self.prompt_text.insert("1.0", workflows.surprise_prompt())

    def _seed_value(self):
        if self.seed_random.get():
            return workflows.random_seed()
        try:
            return int(self.seed_var.get().strip())
        except Exception:
            return workflows.random_seed()

    def _install_dir(self):
        try:
            return Path(self.ctx["get_install_dir"]())
        except Exception:
            return Path.home() / "ComfyUI"

    def _open_web(self):
        webbrowser.open(f"http://127.0.0.1:{config.COMFY_PORT}")

    def _open_file(self, path):
        try:
            if os.name == "nt":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception:
            messagebox.showwarning(config.APP_NAME, f"Could not open:\n{path}")

    def _open_outputs(self):
        comfyui = (self.server.comfyui_dir() if self.server else None) or (self._install_dir() / "ComfyUI")
        outdir = comfyui / "output"
        outdir.mkdir(parents=True, exist_ok=True)
        self._open_file(str(outdir))

    def _pick_video_image(self):
        path = filedialog.askopenfilename(
            title="Pick a start image",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")],
        )
        if path:
            self.vidimg_var.set(path)

    def _use_last(self):
        if self._last_image and Path(self._last_image).is_file():
            self.vidimg_var.set(self._last_image)
        else:
            messagebox.showinfo(
                config.APP_NAME, "Generate an image first — then it can become your video's first frame 🎬"
            )

    def _refresh_server(self):
        threading.Thread(target=self._server_worker, daemon=True).start()

    def _server_worker(self):
        srv = comfy_api.ComfyServer(self._install_dir())
        self.server = srv
        if not srv.is_installed():
            self.q.put(("server", "notinstalled"))
        elif srv.running():
            self.q.put(("server", "ready"))
        else:
            self.q.put(("server", "stopped"))

    def _start_server(self):
        if self.server is None:
            self.server = comfy_api.ComfyServer(self._install_dir())
        if not self.server.is_installed():
            self.q.put(("server", "notinstalled"))
            return
        self._server_wait = time.monotonic()
        self._server_wait_shown = -1
        self.server_var.set("Server: starting… (first start can take a minute)")
        self.server_btn.configure(state="disabled")
        threading.Thread(target=self._start_worker, daemon=True).start()

    def _start_worker(self):
        ready = self.server.start() and self.server.wait_ready(timeout=240.0)
        self.q.put(("server", "ready" if ready else "failed"))

    def _desc_worker(self):
        try:
            stats = comfy_api.system_stats(timeout=4.0)
            dev = (stats.get("devices") or [{}])[0]
            total = dev.get("vram_total", 0) / 1024**3
            free = dev.get("vram_free", 0) / 1024**3
            name = dev.get("name", "GPU")
            if total:
                desc = f"Server: ready · {name} · {free:.1f} of {total:.1f} GB VRAM free"
            else:
                desc = f"Server: ready · {name}"
        except Exception:
            desc = "Server: ready"
        self.q.put(("server_text", desc))

    def _refresh_models(self):
        threading.Thread(target=self._models_worker, daemon=True).start()

    def _comfyui_dir(self):
        if self.server is not None:
            found = self.server.comfyui_dir()
            if found:
                return Path(found)
        return self._install_dir() / "ComfyUI"

    def refresh_models(self):
        self._refresh_models()

    def _models_worker(self):
        api_names = []
        try:
            api_names = comfy_api.list_checkpoints()
        except Exception:
            pass
        disk_names = model_scan.list_checkpoints_on_disk(self._comfyui_dir())
        self.q.put(("models", list(dict.fromkeys(api_names + disk_names))))

    def _svd_present(self):
        comfyui = self._install_dir() / "ComfyUI"
        return (comfyui / "models" / "checkpoints" / config.SVD_CHECKPOINT).is_file()

    def _generate(self):
        if self.generating:
            return
        prompt = self.prompt_text.get("1.0", "end").strip()
        if not prompt:
            messagebox.showinfo(
                config.APP_NAME, "Describe what you want to see first ✨\n\nOr press 'Surprise me' for an idea."
            )
            return
        if self.mode == "image":
            self._generate_image(prompt)
        else:
            self._generate_video(prompt)

    def _generate_image(self, prompt):
        model = self.model_var.get()
        if not model or model.startswith("No models"):
            messagebox.showinfo(
                config.APP_NAME,
                "No image model found.\n\nInstall one on the 🧙 Setup tab (or via the Model Hub), then press ⟳ here.",
            )
            return
        aspect = next((a for a in workflows.ASPECTS if a[0] == self.aspect_var.get()), workflows.ASPECTS[0])
        steps = next((q[1] for q in workflows.QUALITY_STEPS if q[0] == self.quality_var.get()), 25)
        try:
            batch = max(1, min(4, int(self.count_var.get())))
        except Exception:
            batch = 1
        seed = self._seed_value()
        self._begin_gen(f"Generating {batch} image{'s' if batch > 1 else ''} at {aspect[1]}×{aspect[2]}…")
        threading.Thread(
            target=self._image_worker,
            args=(model, prompt, self.neg_var.get(), aspect[1], aspect[2], steps, seed, batch),
            daemon=True,
        ).start()

    def _generate_video(self, prompt):
        src = self.vidimg_var.get().strip()
        if not src or not Path(src).is_file():
            messagebox.showinfo(
                config.APP_NAME, "Pick a start image first 🎬\n\nUse 'Browse' or 'Use my last generated image'."
            )
            return
        if not self._svd_present():
            if messagebox.askyesno(
                config.APP_NAME,
                "Video needs the Stable Video Diffusion XT model (~9.5 GB).\n\nDownload it now?",
            ):
                self._download_svd()
            return
        frames = next((f[1] for f in workflows.VIDEO_FRAMES if f[0] == self.frames_var.get()), 25)
        motion = next((m[1] for m in workflows.MOTION_LEVELS if m[0] == self.motion_var.get()), 127)
        seed = self._seed_value()
        self._begin_gen("Generating video — this takes a few minutes…")
        threading.Thread(target=self._video_worker, args=(prompt, src, frames, motion, seed), daemon=True).start()

    def _begin_gen(self, text):
        self.generating = True
        self.bar.reset()
        self.bar.set_active(True)
        self.gen_var.set(text)
        self.gen_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")

    def _end_gen(self):
        self.generating = False
        self._svd_cancel = None
        self.bar.set_active(False)
        self.gen_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")

    def _cancel(self):
        comfy_api.interrupt()
        if self._svd_cancel is not None:
            self._svd_cancel.set()
        self.gen_var.set("Cancelling…")

    def _ensure_ready(self):
        if self.server is None:
            self.server = comfy_api.ComfyServer(self._install_dir())
        if not self.server.is_installed():
            raise RuntimeError("ComfyUI is not installed yet — use the 🧙 Setup tab first")
        if not self.server.running():
            self.q.put(("gen_status", "Starting ComfyUI server…"))
            if not (self.server.start() and self.server.wait_ready(timeout=240.0)):
                raise RuntimeError("could not start the ComfyUI server — see the 🧙 Setup tab log")

    def _run_prompt(self, graph):
        client_id = uuid.uuid4().hex
        self.ws = comfy_api.WsEvents(client_id)
        self.ws.start()
        pid = comfy_api.queue_prompt(graph, client_id)
        start = time.monotonic()
        while True:
            try:
                ev = self.ws.q.get(timeout=180.0)
            except queue.Empty:
                raise RuntimeError("no progress from ComfyUI for 3 minutes — is the server busy?")
            kind = ev.get("type")
            data = ev.get("data") or {}
            if kind == "_ws_closed":
                raise RuntimeError("lost connection to the ComfyUI server")
            if data.get("prompt_id") not in (None, pid):
                continue
            if kind == "progress":
                value = data.get("value", 0)
                maximum = data.get("max", 0)
                if maximum:
                    elapsed = time.monotonic() - start
                    self.q.put(("gen_progress", value / maximum, value, maximum, elapsed))
            elif kind == "execution_error":
                raise RuntimeError(str(data.get("exception_message") or "generation failed"))
            elif kind == "execution_interrupted":
                raise Cancelled()
            elif kind == "execution_success":
                return pid

    def _close_ws(self):
        if self.ws is not None:
            self.ws.close()
            self.ws = None

    def _collect_outputs(self, pid):
        comfyui = self.server.comfyui_dir() or (self._install_dir() / "ComfyUI")
        outdir = comfyui / "output"
        items = []
        for out in comfy_api.history_outputs(pid):
            name = out.get("filename", "")
            if not name:
                continue
            path = outdir / out.get("subfolder", "") / name
            video = name.lower().endswith((".webm", ".mp4", ".gif"))
            data = b""
            if not video:
                try:
                    data = comfy_api.fetch_bytes(comfy_api.view_path(out))
                except Exception:
                    data = b""
            items.append({"name": name, "path": str(path), "bytes": data, "video": video})
        return items

    def _image_worker(self, model, prompt, negative, width, height, steps, seed, batch):
        try:
            self._ensure_ready()
            graph = workflows.txt2img(model, prompt, negative, width, height, steps, 6.5, seed, batch)
            pid = self._run_prompt(graph)
            self.q.put(("gen_status", "Finishing — loading your images…"))
            items = self._collect_outputs(pid)
            self.q.put(("gen_done", items))
        except Cancelled:
            self.q.put(("gen_cancel", None))
        except Exception as err:
            self.q.put(("gen_error", str(err)))
        finally:
            self._close_ws()

    def _video_worker(self, prompt, src, frames, motion, seed):
        try:
            self._ensure_ready()
            self.q.put(("gen_status", "Uploading start image…"))
            uploaded = comfy_api.upload_image(src)
            graph = workflows.img2vid_svd(
                config.SVD_CHECKPOINT, uploaded, workflows.VIDEO_SIZE[0], workflows.VIDEO_SIZE[1],
                frames, motion, workflows.VIDEO_FPS, workflows.VIDEO_STEPS, workflows.VIDEO_CFG, seed,
            )
            pid = self._run_prompt(graph)
            self.q.put(("gen_status", "Encoding video…"))
            items = self._collect_outputs(pid)
            self.q.put(("gen_done", items))
        except Cancelled:
            self.q.put(("gen_cancel", None))
        except Exception as err:
            self.q.put(("gen_error", str(err)))
        finally:
            self._close_ws()

    def _download_svd(self):
        entry = next((e for e in config.MODEL_HUB if e["key"] == "svd-xt"), None)
        if entry is None:
            return
        dest = self._install_dir() / "ComfyUI" / "models" / "checkpoints" / config.SVD_CHECKPOINT
        dest.parent.mkdir(parents=True, exist_ok=True)
        cancel = threading.Event()
        self._svd_cancel = cancel
        self._begin_gen("Downloading Stable Video Diffusion XT (~9.5 GB)…")
        threading.Thread(target=self._svd_worker, args=(entry["files"][0]["url"], dest, cancel), daemon=True).start()

    def _svd_worker(self, url, dest, cancel):
        def prog(done, total, speed):
            self.q.put(("dl_progress", done, total, speed))

        try:
            download(url, dest, progress=prog, cancel=cancel, log=lambda m: self.q.put(("gen_status", m)))
            self.q.put(("svd_done", True))
        except Cancelled:
            self.q.put(("svd_done", False))
        except Exception as err:
            self.q.put(("gen_error", str(err)))

    def _poll(self):
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        if self._server_wait is not None:
            elapsed = int(time.monotonic() - self._server_wait)
            if elapsed > self._server_wait_shown:
                self._server_wait_shown = elapsed
                self.server_var.set(f"Server: starting… {elapsed}s elapsed (first start can take a minute)")
        self.after(80, self._poll)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "server":
            self._on_server(ev[1])
        elif kind == "server_text":
            self.server_var.set(ev[1])
        elif kind == "models":
            self._on_models(ev[1])
        elif kind == "gen_status":
            self.gen_var.set(ev[1])
        elif kind == "gen_progress":
            self._on_progress(ev[1], ev[2], ev[3], ev[4])
        elif kind == "gen_done":
            self._on_gen_done(ev[1])
        elif kind == "gen_error":
            self._end_gen()
            self.bar.reset()
            self.gen_var.set("Failed — see the message")
            messagebox.showwarning(config.APP_NAME, f"Generation failed:\n\n{ev[1]}")
        elif kind == "gen_cancel":
            self._end_gen()
            self.bar.reset()
            self.gen_var.set("Cancelled")
        elif kind == "dl_progress":
            self._on_dl(ev[1], ev[2], ev[3])
        elif kind == "svd_done":
            self._end_gen()
            if ev[1]:
                self.bar.finish()
                self.gen_var.set("Video model ready 🎬")
                messagebox.showinfo(
                    config.APP_NAME,
                    "Stable Video Diffusion XT downloaded.\n\nPress 'Generate video' whenever you're ready ✨",
                )
            else:
                self.bar.reset()
                self.gen_var.set("Download cancelled")

    def _on_server(self, state):
        self._server_wait = None
        if state == "ready":
            self.server_dot.configure(foreground=theme.GREEN)
            self.server_var.set("Server: ready")
            self.server_btn.configure(state="disabled", text="Running ✓")
            threading.Thread(target=self._desc_worker, daemon=True).start()
            self._refresh_models()
        elif state == "notinstalled":
            self.server_dot.configure(foreground=theme.FAINT)
            self.server_var.set("ComfyUI not installed yet — use the 🧙 Setup tab first")
            self.server_btn.configure(state="disabled", text="Start server")
        elif state == "failed":
            self.server_dot.configure(foreground=theme.RED)
            self.server_var.set("Server failed to start — check the 🧙 Setup tab log")
            self.server_btn.configure(state="normal", text="Start server")
        elif state == "stopped":
            self.server_dot.configure(foreground=theme.GOLD)
            self._start_server()

    def _on_models(self, names):
        if names:
            self.model_combo.configure(values=names)
            if self.model_var.get() not in names:
                pick = next((n for n in names if "xl" in n.lower()), names[0])
                self.model_var.set(pick)
        else:
            self.model_combo.configure(values=[])
            self.model_var.set("No models found — install one or import from your PC")

    def _on_progress(self, pct, value, maximum, elapsed):
        self.bar.set(pct)
        eta = elapsed * (1 - pct) / pct if pct > 0.01 else None
        speed = value / elapsed if elapsed > 0 else 0.0
        eta_text = f"{int(eta // 60)}:{int(eta % 60):02d}" if eta is not None else "…"
        el_text = f"{int(elapsed // 60)}:{int(elapsed % 60):02d}"
        self.gen_var.set(
            f"Step {value}/{maximum} · {int(pct * 100)}% · ETA {eta_text} · elapsed {el_text} · {speed:.1f} it/s"
        )

    def _on_dl(self, done, total, speed):
        if total:
            self.bar.set(done / total)
            self.gen_var.set(
                f"Downloading SVD XT… {done / 1024**3:.1f} / {total / 1024**3:.1f} GB ({speed / 1024**2:.1f} MB/s)"
            )

    def _on_gen_done(self, items):
        self._end_gen()
        self.bar.finish()
        if items:
            self.gen_var.set(
                f"Done ✨  {len(items)} file{'s' if len(items) > 1 else ''} saved — click a result to open it"
            )
            self.empty_label.grid_forget()
            for item in items:
                self._add_thumb(item)
            first = next((i for i in items if not i["video"]), None)
            if first is not None:
                self._last_image = first["path"]
        else:
            self.gen_var.set("Finished, but no output was found — check the outputs folder")

    def _add_thumb(self, item):
        try:
            if item["video"]:
                w = ttk.Label(
                    self.thumbs, text="🎬  " + item["name"] + "  (click to play)", style="CardMuted.TLabel", cursor="hand2"
                )
            elif item["bytes"]:
                img = tk.PhotoImage(data=item["bytes"])
                n = max(1, round(max(img.width(), img.height()) / 170))
                img = img.subsample(n, n)
                w = ttk.Label(self.thumbs, image=img, style="Card.TLabel", cursor="hand2")
                w.image = img
            else:
                w = ttk.Label(self.thumbs, text="🖼  " + item["name"], style="CardMuted.TLabel", cursor="hand2")
        except Exception:
            w = ttk.Label(self.thumbs, text="🖼  " + item["name"], style="CardMuted.TLabel", cursor="hand2")
        w.bind("<Button-1>", lambda e, p=item["path"]: self._open_file(p))
        w.grid(row=self._trow, column=self._tcol, padx=6, pady=6, sticky="w")
        self._tcol += 1
        if self._tcol >= 3:
            self._tcol = 0
            self._trow += 1

    def shutdown(self):
        try:
            comfy_api.interrupt()
        except Exception:
            pass
        self._close_ws()
        if self.server is not None:
            self.server.stop()
