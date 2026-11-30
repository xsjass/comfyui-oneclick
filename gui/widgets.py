"""Custom canvas widgets: aurora hero, rounded cards, step rail and magic progress bar."""

from __future__ import annotations

import math
import random
import tkinter as tk

from . import theme


def _hex(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rgb(c):
    return "#%02x%02x%02x" % (int(c[0]), int(c[1]), int(c[2]))


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class AuroraHero(tk.Canvas):
    STRIP_W = 8

    def __init__(self, parent, title, subtitle, version="", height=140):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, height=height)
        self._height = height
        self._title = title
        self._subtitle = subtitle
        self._version = version
        self._strips = []
        self._orbs = []
        self._sparks = []
        self._confetti = []
        self._t = 0.0
        self._alive = True
        self.bind("<Configure>", self._on_resize)
        self.after(34, self._animate)

    def _on_resize(self, event):
        if event.width < 10:
            return
        self.delete("bg", "orb", "spark", "txt")
        self._strips = []
        n = event.width // self.STRIP_W + 2
        for i in range(n):
            x = i * self.STRIP_W
            self._strips.append(
                self.create_rectangle(x, 0, x + self.STRIP_W, self._height, outline="", fill=theme.BG, tags=("bg",))
            )
        self._orbs = []
        for k in range(2):
            rings = [
                self.create_oval(0, 0, 0, 0, outline="", fill=theme.BG, tags=("orb",))
                for _ in range(7)
            ]
            self._orbs.append({"rings": rings, "phase": k * 2.4 + 0.7})
        self._sparks = []
        glyphs = ["✦", "✧", "✶", "·"]
        for _ in range(16):
            sid = self.create_text(
                0, 0, text=random.choice(glyphs), fill=theme.BG,
                font=theme.text(random.choice((8, 10, 13))), tags=("spark",),
            )
            self._sparks.append(
                {
                    "id": sid,
                    "u": random.random(),
                    "v": random.random(),
                    "sp": 0.3 + random.random() * 0.8,
                    "ph": random.random() * 6.28,
                    "col": random.choice((theme.FG, theme.ACCENT2, theme.PINK, theme.GOLD)),
                }
            )
        self.create_text(26, 42, text=self._title, anchor="w", font=theme.display(23, "bold"), fill=theme.FG, tags=("txt",))
        self.create_text(26, 78, text=self._subtitle, anchor="w", font=theme.text(10), fill=theme.MUTED, tags=("txt",))
        if self._version:
            self.create_text(
                event.width - 26, 42, text=self._version, anchor="e",
                font=theme.text(9, "bold"), fill=theme.INK, tags=("txt",),
            )

    def celebrate(self):
        w = self.winfo_width()
        if w < 10:
            return
        for origin in (w * 0.28, w * 0.72):
            for _ in range(60):
                ang = math.radians(random.uniform(-140, -40))
                spd = random.uniform(2.2, 7.5)
                size = random.uniform(2, 5)
                cid = self.create_rectangle(0, 0, size, size, fill=random.choice(theme.CONFETTI), outline="", tags=("conf",))
                self._confetti.append(
                    {
                        "id": cid,
                        "x": origin,
                        "y": self._height * 0.85,
                        "vx": math.cos(ang) * spd,
                        "vy": math.sin(ang) * spd,
                        "life": random.randint(45, 90),
                    }
                )

    def _animate(self):
        if not self._alive or not self.winfo_exists():
            self._alive = False
            return
        try:
            self._t += 0.016
            w = self.winfo_width()
            if w > 10 and self._strips:
                a = _hex(theme.AURORA[0])
                b = _hex(theme.AURORA[1])
                c = _hex(theme.AURORA[2])
                d = _hex(theme.AURORA[3])
                for i, rid in enumerate(self._strips):
                    u = (i * self.STRIP_W) / max(w, 1)
                    w1 = 0.5 + 0.5 * math.sin(u * 5.2 - self._t * 0.9)
                    w2 = 0.5 + 0.5 * math.sin(u * 3.1 + self._t * 0.55 + 2.1)
                    col = _mix(_mix(a, b, w1), _mix(c, d, w2), 0.45)
                    col = _mix(col, _hex(theme.BG), 0.18)
                    self.itemconfigure(rid, fill=_rgb(col))
                for k, orb in enumerate(self._orbs):
                    base = a if k == 0 else d
                    ou = 0.5 + 0.45 * math.sin(self._t * 0.23 + orb["phase"])
                    ov = 0.5 + 0.4 * math.sin(self._t * 0.31 + orb["phase"] * 2.0)
                    ox, oy = ou * w, ov * self._height
                    for j, ring in enumerate(orb["rings"]):
                        frac = (j + 1) / len(orb["rings"])
                        rr = 26 + j * 16
                        col = _mix(_hex(theme.BG), base, 0.05 + 0.26 * frac)
                        self.coords(ring, ox - rr, oy - rr, ox + rr, oy + rr)
                        self.itemconfigure(ring, fill=_rgb(col))
                for s in self._sparks:
                    s["v"] -= 0.0006 * s["sp"]
                    if s["v"] < -0.06:
                        s["v"] = 1.06
                        s["u"] = random.random()
                    tw = 0.5 + 0.5 * math.sin(self._t * 2.2 * s["sp"] + s["ph"])
                    col = _mix(_hex(theme.BG), _hex(s["col"]), 0.75 * tw)
                    self.coords(s["id"], s["u"] * w, s["v"] * self._height)
                    self.itemconfigure(s["id"], fill=_rgb(col))
            self._update_confetti()
        except tk.TclError:
            pass
        self.after(34, self._animate)

    def _update_confetti(self):
        if not self._confetti:
            return
        alive = []
        for p in self._confetti:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] += 0.16
            p["life"] -= 1
            if p["life"] <= 0 or p["y"] > self._height + 12:
                try:
                    self.delete(p["id"])
                except tk.TclError:
                    pass
                continue
            try:
                self.coords(p["id"], p["x"], p["y"], p["x"] + 3, p["y"] + 3)
                alive.append(p)
            except tk.TclError:
                pass
        self._confetti = alive


class Card(tk.Canvas):
    def __init__(self, parent, radius=12, fill=theme.CARD, border=theme.BORDER, padding=14):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, height=10)
        self._radius = radius
        self._fill = fill
        self._border = border
        self._body = tk.Frame(self, bg=fill)
        self._win = self.create_window(0, 0, anchor="nw", window=self._body)
        self.bind("<Configure>", self._redraw)
        self._body.bind("<Configure>", self._on_body)

    @property
    def body(self):
        return self._body

    def _on_body(self, event):
        self.configure(height=event.height + 2)

    def _redraw(self, event):
        w = event.width
        h = self.winfo_height()
        if w < 6 or h < 6:
            return
        self.delete("shape")
        r = min(self._radius, w / 2 - 1, h / 2 - 1)
        pts = (r, 0, w - r, 0, w, r, w, h - r, w - r, h, r, h, 0, h - r, 0, r)
        self.create_polygon(pts, smooth=True, fill=self._fill, outline=self._border, width=1, tags=("shape",))
        self.coords(self._win, 1, 1)
        self.itemconfigure(self._win, width=w - 2, height=h - 2)


class StepRail(tk.Canvas):
    def __init__(self, parent, labels, height=58):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, height=height)
        self._labels = list(labels)
        self._current = -1
        self._failed = False
        self._finished = False
        self._pulse = 0.0
        self._nodes = []
        self._lines = []
        self.bind("<Configure>", self._layout)
        self.after(60, self._tick)

    def _layout(self, event):
        w = event.width
        if w < 40:
            return
        self.delete("all")
        self._nodes = []
        self._lines = []
        n = len(self._labels)
        margin = 30
        gap = (w - 2 * margin) / max(n - 1, 1)
        y = 15
        for i, label in enumerate(self._labels):
            x = margin + i * gap
            if i > 0:
                self._lines.append(self.create_line(x - gap + 10, y, x - 10, y, fill=theme.BORDER, width=2))
            self._nodes.append(
                {
                    "x": x,
                    "y": y,
                    "halo": self.create_oval(x - 12, y - 12, x + 12, y + 12, outline=theme.ACCENT, width=2, state="hidden"),
                    "dot": self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=theme.BORDER, outline=""),
                    "mark": self.create_text(x, y - 1, text="", font=theme.text(9, "bold"), fill=theme.BG),
                    "txt": self.create_text(x, y + 21, text=label, font=theme.text(8), fill=theme.FAINT),
                }
            )
        self._apply()

    def reset(self):
        self._current = -1
        self._failed = False
        self._finished = False
        self._apply()

    def set_current(self, index):
        self._current = int(index)
        self._failed = False
        self._apply()

    def mark_failed(self):
        self._failed = True
        self._apply()

    def finish(self):
        self._finished = True
        self._apply()

    def _apply(self):
        for i, node in enumerate(self._nodes):
            done = self._finished or (i < self._current)
            active = i == self._current and not self._finished and not self._failed
            failed = i == self._current and self._failed
            if done:
                self.itemconfigure(node["dot"], fill=theme.GREEN)
                self.itemconfigure(node["mark"], text="✓")
                self.itemconfigure(node["txt"], fill=theme.MUTED)
                self.itemconfigure(node["halo"], state="hidden")
            elif active:
                self.itemconfigure(node["dot"], fill=theme.ACCENT)
                self.itemconfigure(node["mark"], text="")
                self.itemconfigure(node["txt"], fill=theme.ACCENT_BRIGHT)
                self.itemconfigure(node["halo"], state="normal", outline=theme.ACCENT_BRIGHT)
            elif failed:
                self.itemconfigure(node["dot"], fill=theme.RED)
                self.itemconfigure(node["mark"], text="✕")
                self.itemconfigure(node["txt"], fill=theme.RED)
                self.itemconfigure(node["halo"], state="hidden")
            else:
                self.itemconfigure(node["dot"], fill=theme.BORDER)
                self.itemconfigure(node["mark"], text="")
                self.itemconfigure(node["txt"], fill=theme.FAINT)
                self.itemconfigure(node["halo"], state="hidden")
        for i, lid in enumerate(self._lines):
            lit = self._finished or (i + 1 <= self._current)
            self.itemconfigure(lid, fill=theme.ACCENT if lit else theme.BORDER)

    def _tick(self):
        if not self.winfo_exists():
            return
        try:
            self._pulse += 0.18
            if 0 <= self._current < len(self._nodes) and not self._finished and not self._failed:
                node = self._nodes[self._current]
                r = 10 + 2.4 * math.sin(self._pulse)
                x, y = node["x"], node["y"]
                self.coords(node["halo"], x - r, y - r, x + r, y + r)
        except tk.TclError:
            pass
        self.after(60, self._tick)


class MagicProgress(tk.Canvas):
    def __init__(self, parent, height=14):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, height=height)
        self._frac = 0.0
        self._active = False
        self._shimmer = 0.0
        self._done = False
        self.bind("<Configure>", lambda e: self._draw())
        self.after(40, self._tick)

    def set(self, frac):
        self._frac = _clamp(float(frac), 0.0, 1.0)
        self._draw()

    def set_active(self, active):
        self._active = bool(active)

    def finish(self):
        self._done = True
        self._active = False
        self._frac = 1.0
        self._draw()

    def reset(self):
        self._done = False
        self._active = False
        self._frac = 0.0
        self._draw()

    def _draw(self):
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 8 or h < 4:
            return
        self.delete("all")
        r = h / 2 - 1
        pts = (1 + r, 1, w - 1 - r, 1, w - 1, 1 + r, w - 1, h - 1 - r, w - 1 - r, h - 1, 1 + r, h - 1, 1, h - 1 - r, 1, 1 + r)
        self.create_polygon(pts, smooth=True, fill=theme.FIELD, outline=theme.BORDER, width=1)
        fw = self._frac * (w - 4)
        if fw > 2:
            strips = 26
            a = _hex(theme.ACCENT)
            b = _hex(theme.ACCENT2)
            for i in range(strips):
                t = i / (strips - 1)
                x0 = 2 + fw * i / strips
                x1 = 2 + fw * (i + 1) / strips
                self.create_rectangle(x0, 3, x1 + 0.5, h - 3, outline="", fill=_rgb(_mix(a, b, t)))
        if self._done:
            self.create_text(w / 2, h / 2, text="✓", font=theme.text(8, "bold"), fill=theme.BG)
        elif self._active and fw > 12:
            sx = 2 + (self._shimmer % 1.0) * fw
            self.create_rectangle(sx, 3, min(sx + 12, 2 + fw), h - 3, fill=theme.FG, stipple="gray25", outline="")

    def _tick(self):
        if not self.winfo_exists():
            return
        if self._active:
            self._shimmer += 0.009
            try:
                self._draw()
            except tk.TclError:
                pass
        self.after(40, self._tick)


class Tooltip:
    def __init__(self, widget, text, delay=450):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after_id = None
        self._tip = None
        widget.bind("<Enter>", self._schedule)
        widget.bind("<Leave>", self._hide)
        widget.bind("<ButtonPress>", self._hide)

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self):
        if self._tip is not None or not self.widget.winfo_exists():
            return
        w = max(len(self.text) * 6 + 18, 60)
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - w // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        x = max(8, min(x, self.widget.winfo_screenwidth() - w - 8))
        self._tip = tip = tk.Toplevel(self.widget)
        tip.configure(bg=theme.PANEL)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            tip, text=self.text, bg=theme.PANEL, fg=theme.FG, padx=8, pady=4,
            font=theme.text(9), highlightthickness=1, highlightbackground=theme.BORDER,
        ).pack()

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
