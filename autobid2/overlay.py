"""Colourful rectangles drawn around (and inside) a target window.

One borderless, transparent, click-through Tk window per target. It follows the target's
position and size, sits directly above it in the z-order, hides when the target is minimized,
and is excluded from screenshots so it never confuses detection.
"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Optional

from . import winapi as W

KEY = "#010101"          # this colour becomes fully transparent


@dataclass
class Box:
    rect: tuple[int, int, int, int]      # x, y, w, h relative to the target's visible top-left
    color: str
    label: str


class TargetOverlay:
    def __init__(self, root: tk.Tk, color: str, label: str, thickness: int = 4):
        self.root = root
        self.color = color
        self.label = label
        self.t = thickness
        self.target: Optional[int] = None
        self.boxes: list[Box] = []
        self.enabled = True
        self.hwnd: Optional[int] = None
        self.capture_excluded = False
        self._geom = None
        self._shown = False
        self._dirty = True

        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.configure(bg=KEY)
        try:
            self.top.attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self.top, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        try:                                   # make it click-through before it is ever shown
            self.top.update_idletasks()
            self.hwnd = int(self.top.wm_frame(), 16)
            self.capture_excluded = W.make_overlay_window(self.hwnd)
        except Exception:  # noqa: BLE001
            self.hwnd = None

    # ------------------------------------------------------------------ public
    def attach(self, hwnd: Optional[int]):
        self.target = hwnd
        self.boxes = []
        self._geom = None
        self._dirty = True
        if not hwnd:
            self._hide()

    def set_boxes(self, boxes: list[Box]):
        if boxes != self.boxes:
            self.boxes = boxes
            self._dirty = True

    def set_enabled(self, on: bool):
        self.enabled = on
        if not on:
            self._hide()

    def hide_temporarily(self):
        self._hide()

    def update(self, skip: set[int]):
        """Call ~10x per second."""
        t = self.target
        if not (self.enabled and t and W.is_showing(t)):
            self._hide()
            return
        try:
            l, top, r, b = W.visible_rect(t)
        except RuntimeError:
            self._hide()
            return
        w, h = max(1, r - l), max(1, b - top)
        geom = (w, h, l, top)
        if geom != self._geom:
            self.top.geometry(f"{w}x{h}+{l}+{top}")   # "+-1920" = left of the main monitor
            self._geom = geom
            self._dirty = True
        if self._dirty:
            self._redraw(w, h)
        if not self._shown:
            self.top.deiconify()
            self._shown = True
            self.top.update_idletasks()
            self.hwnd = int(self.top.wm_frame(), 16)
            self.capture_excluded = W.make_overlay_window(self.hwnd)   # re-apply after mapping
        W.place_just_above(self.hwnd, t, skip)

    # ----------------------------------------------------------------- drawing
    def _hide(self):
        if self._shown:
            self.top.withdraw()
            self._shown = False

    def _tag(self, x: int, y: int, text: str, color: str, above: bool):
        font = ("Segoe UI", 9, "bold")
        tid = self.canvas.create_text(0, 0, text=text, font=font, anchor="nw", fill="white")
        x0, y0, x1, y1 = self.canvas.bbox(tid)
        tw, th = x1 - x0 + 10, y1 - y0 + 4
        ty = y - th if above and y - th >= 0 else y
        self.canvas.create_rectangle(x, ty, x + tw, ty + th, fill=color, outline=color)
        self.canvas.coords(tid, x + 5, ty + 2)
        self.canvas.tag_raise(tid)

    def _redraw(self, w: int, h: int):
        c, t = self.canvas, self.t
        c.delete("all")
        half = t / 2
        c.create_rectangle(half, half, w - half, h - half, outline=self.color, width=t)
        self._tag(t, t, self.label, self.color, above=False)
        for box in self.boxes:
            x, y, bw, bh = box.rect
            pad = 3
            c.create_rectangle(x - pad, y - pad, x + bw + pad, y + bh + pad, outline=box.color, width=3)
            self._tag(x - pad, y - pad - 1, box.label, box.color, above=True)
        self._dirty = False
