"""Workflow graph builders for in-app generation, plus preset content."""

from __future__ import annotations

import random

NEGATIVE_DEFAULT = "blurry, low quality, watermark, text, deformed, ugly, extra limbs"

PROMPT_IDEAS = [
    "a magical glowing fox running through a bioluminescent forest at night, cinematic lighting",
    "an astronaut riding a whale above the clouds, dreamy, ultra detailed",
    "a cozy cabin in a snowy forest, warm lights, winter evening, digital painting",
    "a neon cyberpunk city street in the rain, reflections, cinematic wide shot",
    "a tiny dragon sleeping on a pile of gold coins, cute, highly detailed",
    "a waterfall in a jungle with rainbow mist, golden hour light",
    "a steampunk airship flying over mountains at sunset, epic scale",
    "a bowl of ramen with steam rising, on a wooden table, food photography",
    "a lighthouse on a cliff during a storm, dramatic waves, moody",
    "a friendly robot watering plants in a greenhouse, soft light, cute",
    "an ancient library with floating candles and spiral staircases, fantasy",
    "a sports car on a mountain road at dawn, motion blur, commercial photo",
]

ASPECTS = [
    ("Square 1:1", 1024, 1024),
    ("Landscape 3:2", 1216, 832),
    ("Portrait 2:3", 832, 1216),
    ("Wide 16:9", 1344, 768),
    ("Tall 9:16", 768, 1344),
]

QUALITY_STEPS = [
    ("Fast ⚡ (12 steps)", 12),
    ("Balanced ✨ (25 steps)", 25),
    ("Max 🌟 (40 steps)", 40),
]

MOTION_LEVELS = [
    ("Subtle 🍃", 96),
    ("Normal 🚶", 127),
    ("Wild 🌪", 175),
]

VIDEO_FRAMES = [
    ("Short · 16 frames", 16),
    ("Standard · 25 frames", 25),
    ("Long · 32 frames", 32),
]

VIDEO_SIZE = (1024, 576)
VIDEO_FPS = 8
VIDEO_STEPS = 20
VIDEO_CFG = 2.5


def random_seed():
    return random.randint(0, 2**32 - 1)


def surprise_prompt():
    return random.choice(PROMPT_IDEAS)


def txt2img(ckpt, positive, negative, width, height, steps, cfg, seed, batch, prefix="ComfyUI"):
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": batch}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": positive, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}},
    }


def img2vid_svd(ckpt, image, width, height, frames, motion_bucket, fps, steps, cfg, seed, prefix="ComfyUI-Video"):
    return {
        "1": {"class_type": "ImageOnlyCheckpointLoader", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "LoadImage", "inputs": {"image": image}},
        "3": {
            "class_type": "SVD_img2vid_Conditioning",
            "inputs": {
                "clip_vision": ["1", 1],
                "init_image": ["2", 0],
                "vae": ["1", 2],
                "width": width,
                "height": height,
                "video_frames": frames,
                "motion_bucket_id": motion_bucket,
                "fps": fps,
                "augmentation_level": 0.0,
            },
        },
        "4": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": "euler",
                "scheduler": "karras",
                "denoise": 1.0,
                "model": ["1", 0],
                "positive": ["3", 0],
                "negative": ["3", 1],
                "latent_image": ["3", 2],
            },
        },
        "5": {"class_type": "VAEDecode", "inputs": {"samples": ["4", 0], "vae": ["1", 2]}},
        "6": {
            "class_type": "SaveAnimatedWEBM",
            "inputs": {
                "images": ["5", 0],
                "filename_prefix": prefix,
                "fps": fps,
                "lossless": False,
                "quality": 90,
                "method": "default",
            },
        },
    }
