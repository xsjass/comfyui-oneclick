# ComfyUI One-Click Setup

![platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![python](https://img.shields.io/badge/python-stdlib%20only-success)

A desktop app that installs and configures [ComfyUI](https://github.com/comfyanonymous/ComfyUI) locally with **one click**.

It detects your hardware, downloads everything (Python, PyTorch, ComfyUI, ComfyUI-Manager and a starter model), tunes the configuration to your PC, and generates ready-to-use launch scripts. No Git, no terminal, no admin rights.

## Features

- **One button** - detects, downloads, installs, configures
- **Hardware-aware**: GPU vendor, VRAM, RAM, disk space and NVIDIA driver version are all detected
- **Right PyTorch build for your PC**: CUDA 12.4 / 12.1 for NVIDIA, DirectML for AMD / Intel Arc, Metal (MPS) on Apple Silicon, CPU fallback
- **Portable Python 3.12** downloaded automatically if you don't have Python (no installer, no admin)
- **Launch flags tuned to your VRAM**: `--lowvram`, `--novram`, `--directml`, `--cpu` as needed
- **Starter model picked for your GPU**: SDXL 1.0 on 6 GB+ VRAM, SD 1.5 fp16 below that
- **Model Hub**: add FLUX.1 Schnell, DreamShaper 8, SD Turbo, upscalers and more with one click after install
- **Generate inside the app**: the ✨ Create tab turns prompts into images and videos - no node wires, no browser, no jargon
- **Live ETA while generating**: step counter, percentage, elapsed and remaining time, it/s
- **Resumable downloads** - cancel any time, run again to continue where you left off
- Generates `run_comfyui` script, `uninstall` script, optional desktop shortcut
- Everything lives in one folder - nothing is installed system-wide

### The interface

A dark "cosmic" desktop UI built on plain tkinter - no Electron, no bundled browser, still 100% Python stdlib:

- animated **aurora header** with drifting glow orbs and sparkles - plus confetti when your install completes
- **glowing step rail** tracking the 8 install stages (System → Python → ComfyUI → PyTorch → Deps → Manager → Models → Launch)
- **gradient progress bar** with a live shimmer; per-download size and speed in the status line
- rounded cards, dark title bar, custom app icon, color-coded log (steps, successes, warnings, pip output)
- **VRAM-fit hints** next to the model picker (e.g. "SDXL on 4 GB VRAM works but is slow - SD 1.5 is smoother")
- **Launch when finished** checkbox - ComfyUI opens in your browser the moment the install completes

## Quick start

### Windows (recommended)

1. Download `ComfyUI-OneClick-Setup.exe` from [Releases](../../releases)
2. Run it (no install, no admin) and click **Install ComfyUI**
3. Switch to the **✨ Create** tab, type what you want to see, press **Generate** - done
4. Advanced? Click **Launch ComfyUI** / **Full ComfyUI ↗** for the classic node interface at http://127.0.0.1:8188

### From source (any OS)

```bash
git clone https://github.com/xsjass/comfyui-oneclick.git
cd comfyui-oneclick
python app.py
```

Needs any Python 3.8+ with tkinter (included by default on Windows and macOS).

### CLI mode

```bash
python app.py --dry-run          # show what would be installed for this PC, no downloads
python app.py --cli              # full install in the terminal
python app.py --cli --model sdxl --install-dir D:\AI\ComfyUI
```

## What gets installed

| Component | Source | Location |
|---|---|---|
| ComfyUI (latest master) | github.com/comfyanonymous/ComfyUI | `<install dir>\ComfyUI` |
| Python 3.12 (portable) or venv | python.org | `<install dir>\python` or `venv` |
| PyTorch | download.pytorch.org / PyPI | inside that Python env |
| ComfyUI-Manager | github.com/ltdrdata/ComfyUI-Manager | `ComfyUI\custom_nodes\` |
| Starter model + SDXL VAE | huggingface.co | `ComfyUI\models\checkpoints`, `models\vae` |
| Launch / uninstall scripts | generated | `<install dir>` |

## Model Hub

After installing, open the **Model Hub** to add curated models with one click. They download straight into the right `ComfyUI\models` folders and appear in ComfyUI immediately - no hunting for files, no manual placement:

| Model | Size | Best for |
|---|---|---|
| FLUX.1 Schnell (fp8) | ~17.4 GB | state-of-the-art quality in 4 steps (8 GB+ VRAM) |
| Stable Diffusion XL Base 1.0 | ~7.2 GB | the modern classic checkpoint |
| SD Turbo | ~4.4 GB | 1-step drafts in seconds |
| Stable Diffusion 1.5 (fp16) | ~2.1 GB | light and fast, runs on almost anything |
| DreamShaper 8 | ~2.0 GB | versatile SD1.5 finetune, great all-rounder |
| 4x-UltraSharp upscaler | ~67 MB | 4× upscaling for any output |
| Stable Video Diffusion XT | ~9.5 GB | image → video (used by the Create tab) |

Each entry shows a VRAM-fit hint for *your* GPU, downloads are resumable and cancelable, and you can queue several models at once.

## Generate inside the app

The **✨ Create** tab is image generation for everyone - no nodes, no wiring, no manual downloads:

- **Type a prompt → press Generate.** That's it. Or press **🎲 Surprise me** for a ready-made idea.
- Negative prompt prefilled, model auto-detected from what's installed, sizes as friendly aspect ratios (1:1, 16:9…), quality as Fast / Balanced / Max, 1-4 images per run, random or fixed seed.
- **Live progress with ETA**: `Step 14/25 · 56% · ETA 0:09 · elapsed 0:11 · 1.3 it/s` updates every step.
- **Results gallery**: thumbnails appear as they finish - click one to open the full file, or open the outputs folder.
- **🎬 Video mode**: turn any generated image into a short clip (Stable Video Diffusion). Pick a start image, length and motion - the 9.5 GB video model downloads on first use with one click.
- The ComfyUI server starts automatically when you open the tab; **Full ComfyUI ↗** opens the classic interface any time.

## How it adapts to your PC

| Your hardware | PyTorch | Launch flags | Default model |
|---|---|---|---|
| NVIDIA, driver 550+ | CUDA 12.4 | *(auto VRAM mgmt)* | SDXL if 6 GB+ VRAM, else SD 1.5 |
| NVIDIA, driver 531+ | CUDA 12.1 | *(auto VRAM mgmt)* | same |
| NVIDIA, < 4 GB VRAM | CUDA | `--lowvram` / `--novram` | SD 1.5 |
| AMD / Intel Arc (Windows) | DirectML | `--directml` | SDXL if 6 GB+ VRAM, else SD 1.5 |
| Apple Silicon | PyPI (MPS) | *(Metal auto)* | SDXL if 16 GB+ RAM, else SD 1.5 |
| No GPU detected | CPU | `--cpu` | SD 1.5 |

Disk space is checked before install starts (~7.5 GB + model for CUDA builds).

## Building the Windows EXE

Locally:

```bat
build_exe.bat
```

Automatically on GitHub: pushing a tag `v*` (e.g. `git tag v1.0.0 && git push --tags`) triggers `.github/workflows/build-release.yml`, which builds the EXE with PyInstaller and attaches it to a GitHub Release.

## Releasing on GitHub

```bash
git init && git add . && git commit -m "ComfyUI One-Click Setup v1.0.0"
gh repo create comfyui-oneclick --public --source . --push
git tag v1.0.0 && git push --tags
```

The workflow builds and attaches `ComfyUI-OneClick-Setup.exe` to the release.

## Troubleshooting

- **SmartScreen / antivirus warns about the EXE** - it is unsigned; click "More info > Run anyway", or build it yourself from source.
- **"NVIDIA driver looks old"** - update your driver from nvidia.com so CUDA 12.4 wheels work.
- **DirectML is slow** - DirectML works everywhere but CUDA on NVIDIA is much faster for image generation.
- **Download failed / flaky network** - downloads auto-retry and resume; just press Install again.
- **Cancel mid-install** - partial downloads (`.part` files) are kept and resumed on the next run.
- **Update ComfyUI** - press Install again; it re-downloads ComfyUI master and skips models you already have.

## Notes

- ComfyUI itself is licensed GPL-3.0 by its authors; this tool only downloads it.
- Models have their own licenses (SDXL: CreativeML Open RAIL++-M, SD 1.5: CreativeML OpenRAIL-M). Review them before commercial use.

## License

[MIT](LICENSE)
