"""Read and fill an application form FROM THE SCREEN (OCR + picture analysis) - the way a person
sees it. Used when Chrome does not expose the form through UI Automation.

On a screenshot of the page:
  * input boxes   = light-bordered rectangles; a ▼/chevron at the right = dropdown, tall = text area
  * labels        = the OCR line just above a box (left-aligned with it)
  * required      = "*" in the label, or a red asterisk next to it (OCR often drops it)
  * radio buttons / checkboxes = small circles / squares with their option text to the right;
    the question is the line just above the first one
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np
from PIL import Image

Rect = tuple[int, int, int, int]          # left, top, right, bottom


@dataclass
class ScreenField:
    kind: str                             # text | textarea | select | radio | checkbox | checkbox_group
    label: str
    rect: Rect                            # the box (or the whole group) on the screenshot
    required: bool = False
    value: object = ""
    options: list[str] = field(default_factory=list)
    option_rects: dict = field(default_factory=dict)      # option -> rect of its circle / square
    option_state: dict = field(default_factory=dict)      # option -> checked?

    @property
    def key(self) -> tuple[str, str]:
        return (self.kind, re.sub(r"[^a-z0-9]+", " ", self.label.lower()).strip())


# ------------------------------------------------------------------------------------ boxes
def detect_boxes(arr: np.ndarray) -> list[Rect]:
    g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    mask = (g < 235).astype(np.uint8)
    cs, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    H, W = g.shape
    out: list[Rect] = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        if w < 60 or not 26 <= h <= 400 or w > W * 0.98:
            continue
        inner = g[y + 4:y + h - 4, x + 4:x + w - 4]
        if inner.size == 0:
            continue
        bg = np.median(inner)
        if bg < 200 or (inner < bg - 60).mean() > 0.35:     # not a light, mostly empty box
            continue
        edge = np.concatenate([g[y, x + 8:x + w - 8], g[y + h - 1, x + 8:x + w - 8]])
        if edge.size == 0 or (edge < bg - 15).mean() < 0.8:  # needs a continuous border line
            continue
        r = (x, y, x + w, y + h)
        if all(not (abs(r[0] - o[0]) < 4 and abs(r[1] - o[1]) < 4) for o in out):
            out.append(r)
    return sorted(out, key=lambda r: (r[1], r[0]))


def is_dropdown(arr: np.ndarray, box: Rect) -> bool:
    l, t, r, b = box
    zone = cv2.cvtColor(arr[t + 6:b - 6, max(l, r - 44):r - 6], cv2.COLOR_RGB2GRAY)
    return zone.size > 0 and int((zone < 140).sum()) >= 12


# --------------------------------------------------------------------------- choices
def detect_choices(arr: np.ndarray) -> list[tuple[Rect, str, bool]]:
    """Small circles (radio) and squares (checkbox): (rect, 'radio'|'checkbox', checked)."""
    g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    mask = (g < 200).astype(np.uint8)
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        if not (11 <= w <= 30 and 11 <= h <= 30 and 0.8 <= w / h <= 1.25):
            continue
        area = cv2.contourArea(c)
        if area < 0.5 * w * h:
            continue
        inner = g[y + 3:y + h - 3, x + 3:x + w - 3]
        if inner.size == 0:
            continue
        approx = cv2.approxPolyDP(c, 0.12 * cv2.arcLength(c, True), True)
        shape = "checkbox" if len(approx) == 4 and area > 0.82 * w * h else "radio"
        checked = (inner < 150).mean() > 0.18
        out.append(((x, y, x + w, y + h), shape, checked))
    return sorted(out, key=lambda o: (o[0][1], o[0][0]))


# ----------------------------------------------------------------------------- labels
def _red_star(arr: np.ndarray, rect: Rect) -> bool:
    l, t, r, b = rect
    zone = arr[max(0, t - 4):b + 4, max(0, l):min(arr.shape[1], r + 24)]
    if zone.size == 0:
        return False
    red = (zone[:, :, 0] > 170) & (zone[:, :, 1] < 110) & (zone[:, :, 2] < 110)
    return int(red.sum()) >= 3


def _clean(text: str) -> str:
    return re.sub(r"\s*\*+\s*$", "", re.sub(r"\s+", " ", text)).strip()


def _inside(r: Rect, box: Rect, pad: int = 2) -> bool:
    return r[0] >= box[0] - pad and r[1] >= box[1] - pad and r[2] <= box[2] + pad and r[3] <= box[3] + pad


def read_screen(img: Image.Image, lines) -> list[ScreenField]:
    """All form fields visible on one screenshot. `lines` = OCR lines of that screenshot."""
    arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
    boxes = detect_boxes(arr)
    used = set()
    fields: list[ScreenField] = []
    for box in boxes:
        l, t, r, b = box
        label_line, best = None, None
        for i, ln in enumerate(lines):
            lr = ln.rect
            gap = t - lr[3]
            if 0 <= gap <= 45 and box[0] - 10 <= lr[0] <= l + max(40, min(220, (r - l) // 2)):
                if best is None or gap < best:
                    label_line, best = i, gap
        if label_line is None:
            continue
        used.add(label_line)
        ln = lines[label_line]
        label = _clean(ln.text)
        if not label:
            continue
        inside = [x.text for x in lines if _inside(x.rect, box)]
        kind = "select" if is_dropdown(arr, box) else ("textarea" if b - t > 70 else "text")
        fields.append(ScreenField(kind, label, box, "*" in ln.text or _red_star(arr, ln.rect),
                                  " ".join(inside).strip()))
    # radio buttons / checkboxes
    choices = detect_choices(arr)
    groups: list[list] = []
    for rect, shape, checked in choices:
        if any(_inside(rect, f.rect) for f in fields):
            continue
        text_i = None
        for i, ln in enumerate(lines):
            lr = ln.rect
            if 0 <= lr[0] - rect[2] <= 40 and lr[1] <= (rect[1] + rect[3]) // 2 <= lr[3] + 4:
                text_i = i
                break
        if text_i is None:
            continue
        used.add(text_i)
        opt = _clean(lines[text_i].text)
        g = groups[-1] if groups else None
        if g and g[0]["shape"] == shape and (rect[1] - g[-1]["rect"][3] < 60):
            g.append({"rect": rect, "shape": shape, "checked": checked, "text": opt})
        else:
            groups.append([{"rect": rect, "shape": shape, "checked": checked, "text": opt}])
    for g in groups:
        top = min(o["rect"][1] for o in g)
        q, qgap = None, None
        for i, ln in enumerate(lines):
            if i in used:
                continue
            gap = top - ln.rect[3]
            if 0 <= gap <= 90 and (qgap is None or gap < qgap):
                q, qgap = i, gap
        shape = g[0]["shape"]
        rects = [o["rect"] for o in g]
        whole = (min(x[0] for x in rects), min(x[1] for x in rects), max(x[2] for x in rects), max(x[3] for x in rects))
        if shape == "checkbox" and len(g) == 1:
            o = g[0]
            label = o["text"] if (q is None or len(o["text"]) > 25) else f"{_clean(lines[q].text)}"
            f = ScreenField("checkbox", label, o["rect"], _red_star(arr, o["rect"]) or "*" in o["text"],
                            bool(o["checked"]))
            f.options, f.option_rects = [o["text"]], {o["text"]: o["rect"]}
            fields.append(f)
            continue
        qtext = lines[q].text if q is not None else ""
        kind = "radio" if shape == "radio" else "checkbox_group"
        f = ScreenField(kind, _clean(qtext) or g[0]["text"], whole,
                        "*" in qtext or (q is not None and _red_star(arr, lines[q].rect)))
        f.options = [o["text"] for o in g]
        f.option_rects = {o["text"]: o["rect"] for o in g}
        f.option_state = {o["text"]: o["checked"] for o in g}
        on = [o["text"] for o in g if o["checked"]]
        f.value = (on[0] if on else "") if kind == "radio" else on
        fields.append(f)
    return sorted(fields, key=lambda f: (f.rect[1], f.rect[0]))


# ------------------------------------------------------------------------------- filling
def fill(sf: ScreenField, value, origin: tuple[int, int], gui, paste) -> str:
    """Fill one on-screen field. `gui` = pyautogui, `paste(text)` = clipboard + Ctrl+V."""
    ox, oy = origin
    l, t, r, b = sf.rect
    if sf.kind in ("text", "textarea"):
        gui.click(ox + l + min(40, (r - l) // 3), oy + (t + b) // 2 if sf.kind == "text" else oy + t + 18)
        gui.hotkey("ctrl", "a")
        paste(str(value))
        return "typed"
    if sf.kind == "select":
        gui.click(ox + (l + r) // 2, oy + (t + b) // 2)
        time.sleep(0.5)
        gui.write(str(value)[:60], interval=0.02)          # searchable dropdowns filter; native ones jump
        time.sleep(0.8)
        gui.press("enter")
        return f"chose {value!r}"
    if sf.kind == "checkbox":
        checked = bool(sf.value)
        if checked != bool(value):
            gui.click(ox + (l + r) // 2, oy + (t + b) // 2)
        return "checked" if value else "unchecked"
    if sf.kind == "radio":
        rect = sf.option_rects.get(value)
        if rect is None:
            raise ValueError(f"option {value!r} not on screen")
        gui.click(ox + (rect[0] + rect[2]) // 2, oy + (rect[1] + rect[3]) // 2)
        return f"selected {value!r}"
    if sf.kind == "checkbox_group":
        want = set(value if isinstance(value, list) else [value])
        for opt, rect in sf.option_rects.items():
            if bool(sf.option_state.get(opt)) != (opt in want):
                gui.click(ox + (rect[0] + rect[2]) // 2, oy + (rect[1] + rect[3]) // 2)
        return "checked " + ", ".join(sorted(want))
    raise ValueError(f"cannot fill a {sf.kind}")
