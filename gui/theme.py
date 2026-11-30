"""Palette, fonts and platform polish for the GUI."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

BG = "#0a0a0a"
PANEL = "#262626"
CARD = "#171717"
FIELD = "#141414"
BORDER = "#2e2e2e"
HOVER = "#404040"
FG = "#fafafa"
MUTED = "#d4d4d4"
FAINT = "#a3a3a3"
ACCENT = "#7c3aed"
ACCENT_BRIGHT = "#a78bfa"
ACCENT_DEEP = "#6d28d9"
ACCENT2 = "#4cc9f0"
PINK = "#f471b5"
GREEN = "#4ade80"
RED = "#f87171"
GOLD = "#fbbf24"
INK = "#ffffff"

AURORA = ("#5b4bd8", "#7c5cf0", "#3f9fe0", "#b06ee0")
CONFETTI = ("#7c3aed", "#4cc9f0", "#f471b5", "#fbbf24", "#4ade80", "#fafafa")

DISPLAY = "Segoe UI Variable Display" if sys.platform == "win32" else "Helvetica Neue"
TEXT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
MONO = "Cascadia Code" if sys.platform == "win32" else "DejaVu Sans Mono"


def display(size, weight="normal"):
    return (DISPLAY, size, weight)


def text(size, weight="normal"):
    return (TEXT, size, weight)


def mono(size):
    return (MONO, size)


def enable_dark_titlebar(root):
    if sys.platform != "win32":
        return
    try:
        value = ctypes.c_int(1)
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        r, g, b = (int(BG[i:i + 2], 16) for i in (1, 3, 5))
        caption = ctypes.c_int(r | (g << 8) | (b << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
    except Exception:
        pass


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel
    return Path(__file__).resolve().parent.parent / rel


def apply_window_icon(root):
    try:
        import tkinter as tk

        icon = resource_path("assets/icon.png")
        if icon.is_file():
            root.iconphoto(True, tk.PhotoImage(file=str(icon)))
    except Exception:
        pass
