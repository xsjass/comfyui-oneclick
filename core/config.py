"""Constants and download URLs used by the installer."""

from __future__ import annotations

APP_NAME = "ComfyUI One-Click Setup"
APP_VERSION = "1.0.0"

EMBED_PYTHON_VERSION = "3.12.10"
EMBED_PYTHON_URL = f"https://www.python.org/ftp/python/{EMBED_PYTHON_VERSION}/python-{EMBED_PYTHON_VERSION}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"

COMFYUI_ZIP_URL = "https://github.com/comfyanonymous/ComfyUI/archive/refs/heads/master.zip"
COMFYUI_MANAGER_ZIP_URL = "https://github.com/ltdrdata/ComfyUI-Manager/archive/refs/heads/main.zip"
MINGIT_URL = "https://github.com/git-for-windows/git/releases/download/v2.47.1.windows.1/MinGit-2.47.1-busybox-64-bit.zip"

TORCH_INDEX_CU128 = "https://download.pytorch.org/whl/cu128"
TORCH_INDEX_CPU = "https://download.pytorch.org/whl/cpu"

MODELS = {
    "sd15": {
        "label": "Stable Diffusion 1.5 (fp16, ~2.1 GB)",
        "url": "https://huggingface.co/Comfy-Org/stable-diffusion-v1-5-archive/resolve/main/v1-5-pruned-emaonly-fp16.safetensors",
        "filename": "v1-5-pruned-emaonly-fp16.safetensors",
        "subdir": "checkpoints",
        "size_gb": 2.1,
    },
    "sdxl": {
        "label": "Stable Diffusion XL Base 1.0 (~6.9 GB)",
        "url": "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors",
        "filename": "sd_xl_base_1.0.safetensors",
        "subdir": "checkpoints",
        "size_gb": 6.9,
    },
}

SDXL_VAE = {
    "label": "SDXL VAE fp16 fix (~336 MB)",
    "url": "https://huggingface.co/madebyollin/sdxl-vae-fp16-fix/resolve/main/diffusion_pytorch_model.safetensors",
    "filename": "sdxl_vae_fp16_fix.safetensors",
    "subdir": "vae",
    "size_gb": 0.34,
}

MODEL_CHOICES = ("auto", "sd15", "sdxl", "none")

AUTO_SDXL_MIN_VRAM_GB = 6.0
AUTO_SDXL_MIN_APPLE_RAM_GB = 16.0
LOW_VRAM_GB = 4.0
NO_VRAM_GB = 2.0

BASE_DISK_GB = {"cuda": 7.5, "directml": 5.0, "mps": 4.5, "cpu": 4.5}
DISK_HEADROOM_GB = 1.0

USER_AGENT = f"{APP_NAME.replace(' ', '-')}/{APP_VERSION}"
DOWNLOAD_CHUNK_BYTES = 512 * 1024
DOWNLOAD_RETRIES = 4

MIN_PYTHON = (3, 10)
MAX_PYTHON = (3, 12)

COMFY_PORT = 8188
SVD_CHECKPOINT = "svd_xt.safetensors"

MODEL_HUB = [
    {
        "key": "flux-schnell",
        "name": "FLUX.1 Schnell (fp8)",
        "desc": "State-of-the-art quality in 4 steps",
        "size_gb": 17.4,
        "min_vram_gb": 8.0,
        "files": [
            {
                "url": "https://huggingface.co/Comfy-Org/flux1-schnell/resolve/main/split_files/diffusion_models/flux1-schnell-fp8.safetensors",
                "subdir": "diffusion_models",
                "filename": "flux1-schnell-fp8.safetensors",
            },
            {
                "url": "https://huggingface.co/Comfy-Org/flux1-schnell/resolve/main/split_files/text_encoders/clip_l.safetensors",
                "subdir": "text_encoders",
                "filename": "clip_l.safetensors",
            },
            {
                "url": "https://huggingface.co/Comfy-Org/flux1-schnell/resolve/main/split_files/text_encoders/t5xxl_fp8_e4m3fn.safetensors",
                "subdir": "text_encoders",
                "filename": "t5xxl_fp8_e4m3fn.safetensors",
            },
            {
                "url": "https://huggingface.co/Comfy-Org/flux1-schnell/resolve/main/split_files/vae/ae.safetensors",
                "subdir": "vae",
                "filename": "ae.safetensors",
            },
        ],
    },
    {
        "key": "sdxl",
        "name": "Stable Diffusion XL Base 1.0",
        "desc": "The modern classic checkpoint",
        "size_gb": 7.2,
        "min_vram_gb": 6.0,
        "files": [
            {"url": MODELS["sdxl"]["url"], "subdir": "checkpoints", "filename": MODELS["sdxl"]["filename"]},
            {"url": SDXL_VAE["url"], "subdir": "vae", "filename": SDXL_VAE["filename"]},
        ],
    },
    {
        "key": "sd15",
        "name": "Stable Diffusion 1.5 (fp16)",
        "desc": "Light and fast classic",
        "size_gb": 2.1,
        "min_vram_gb": 2.0,
        "files": [
            {"url": MODELS["sd15"]["url"], "subdir": "checkpoints", "filename": MODELS["sd15"]["filename"]}
        ],
    },
    {
        "key": "dreamshaper",
        "name": "DreamShaper 8",
        "desc": "Versatile SD1.5 finetune",
        "size_gb": 2.0,
        "min_vram_gb": 4.0,
        "files": [
            {
                "url": "https://huggingface.co/Lykon/DreamShaper/resolve/main/DreamShaper_8_pruned.safetensors",
                "subdir": "checkpoints",
                "filename": "DreamShaper_8_pruned.safetensors",
            }
        ],
    },
    {
        "key": "sd-turbo",
        "name": "SD Turbo",
        "desc": "1-step drafts in seconds",
        "size_gb": 4.4,
        "min_vram_gb": 4.0,
        "files": [
            {
                "url": "https://huggingface.co/stabilityai/sd-turbo/resolve/main/sd_turbo.safetensors",
                "subdir": "checkpoints",
                "filename": "sd_turbo.safetensors",
            }
        ],
    },
    {
        "key": "ultrasharp",
        "name": "4x-UltraSharp upscaler",
        "desc": "4× upscaling model",
        "size_gb": 0.1,
        "min_vram_gb": 0.0,
        "files": [
            {
                "url": "https://huggingface.co/uwg/upscaler/resolve/main/4x-UltraSharp.pth",
                "subdir": "upscale_models",
                "filename": "4x-UltraSharp.pth",
            }
        ],
    },
    {
        "key": "svd-xt",
        "name": "Stable Video Diffusion XT",
        "desc": "Image → video model (used by the Create tab)",
        "size_gb": 9.5,
        "min_vram_gb": 8.0,
        "files": [
            {
                "url": "https://huggingface.co/stabilityai/stable-video-diffusion-img2vid-xt/resolve/main/svd_xt.safetensors",
                "subdir": "checkpoints",
                "filename": "svd_xt.safetensors",
            }
        ],
    },
]
