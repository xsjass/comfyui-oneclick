"""Find model files already on the PC and classify them into ComfyUI model folders."""

from __future__ import annotations

import os
import time
from pathlib import Path

MODEL_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf")
CHECKPOINT_EXTS = (".safetensors", ".ckpt", ".pt", ".pth", ".gguf")
MIN_SIZE = 10 * 1024 * 1024
MAX_RESULTS = 300

CATEGORIES = (
    "checkpoints",
    "loras",
    "vae",
    "text_encoders",
    "controlnet",
    "upscale_models",
    "embeddings",
    "diffusion_models",
    "unet",
    "clip",
    "clip_vision",
    "hypernetworks",
    "photomaker",
)

SKIP_DIRS = {
    "appdata", "programdata", "windows", "windowsapps", "perflogs", "recovery",
    "intel", "drivers", "program files", "program files (x86)",
    "$recycle.bin", "system volume information", "node_modules", "__pycache__",
    "site-packages", "build-venv", "venv", "env", "lib", "libs", "bin", "obj",
    "dist", "build", "cache", "caches", "temp", "tmp", ".git", ".svn", ".idea",
    ".vscode", "games", "onedrive_temp", "custom_nodes", "output", "outputs",
}


def classify(name, size):
    n = name.lower()
    if n.endswith(".gguf"):
        return "unet"
    if "vae" in n:
        return "vae"
    if "lora" in n or "lycoris" in n or "locon" in n or "loha" in n:
        return "loras"
    if "control" in n or "t2i-adapter" in n or "ip-adapter" in n or "reference-only" in n:
        return "controlnet"
    if "upscale" in n or "realesr" in n or "esrgan" in n or "scunet" in n or (
        n.startswith(("1x", "2x", "4x", "8x")) and size < 200 * 1024 * 1024
    ):
        return "upscale_models"
    if "embed" in n or n.startswith("ti_") or "textual" in n:
        return "embeddings"
    if "t5" in n or "clip_l" in n or "clip_g" in n or "text_encoder" in n or "tokenizer" in n:
        return "text_encoders"
    if "flux" in n or "unet" in n or "diffusion_model" in n:
        return "diffusion_models"
    if "clip_vision" in n:
        return "clip_vision"
    if "photomaker" in n:
        return "photomaker"
    if "hyper" in n:
        return "hypernetworks"
    if size >= 1024**3:
        return "checkpoints"
    return "loras"


def _finish(found):
    return sorted(found.values(), key=lambda m: -m["size"])


def scan(extra_roots=(), budget_s=25.0):
    found = {}
    deadline = time.monotonic() + budget_s
    roots = [Path.home()] + [Path(r) for r in extra_roots]
    for root in roots:
        try:
            root = root.resolve()
        except OSError:
            continue
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
            if time.monotonic() > deadline or len(found) >= MAX_RESULTS:
                return _finish(found)
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() not in MODEL_EXTS:
                    continue
                p = Path(dirpath) / fn
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size < MIN_SIZE:
                    continue
                found[str(p).lower()] = {
                    "path": str(p),
                    "name": fn,
                    "size": st.st_size,
                    "category": classify(fn, st.st_size),
                }
    return _finish(found)


def comfy_model_files(comfyui_dir):
    root = Path(comfyui_dir) / "models"
    names = set()
    if not root.is_dir():
        return names
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in MODEL_EXTS:
                names.add(fn.lower())
    return names


def list_checkpoints_on_disk(comfyui_dir):
    root = Path(comfyui_dir) / "models" / "checkpoints"
    names = []
    if not root.is_dir():
        return names
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in CHECKPOINT_EXTS:
            names.append(p.name)
    return sorted(set(names))
