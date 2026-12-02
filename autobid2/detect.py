"""Find ChatGPT's chat box (composer) and send button in a screenshot of the ChatGPT window.

Strategy
  1. Page background = the most common colour in the lower part of the window.
  2. Send button = best match of the captured button pictures (ready arrow / idle voice),
     compared by glyph SHAPE and by COLOUR, at a few scales.
  3. Chat box = the smallest shape that stands out from the page background and encloses
     the button (works for the dark theme's filled box and the light theme's outlined box).
  4. Fallbacks: no button picture matched -> chat box = lowest wide box near the bottom,
     button = rightmost round blob inside it (catches grey/disabled and stop states).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np
from PIL import Image

Rect = tuple[int, int, int, int]  # x, y, w, h (pixels, relative to the screenshot)

SCALES = (1.0, 0.9, 1.1, 0.8, 1.25, 0.67, 1.5)


@dataclass
class Detection:
    chat_box: Optional[Rect] = None
    send_button: Optional[Rect] = None
    button_state: str = "unknown"          # ready | idle | unknown
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.chat_box is not None and self.send_button is not None


def _gray(a: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)


def match_button(hay: np.ndarray, tpl: np.ndarray, shape_thr=0.82, color_thr=0.93) -> Optional[tuple[Rect, float]]:
    """Template match by glyph shape (template centre, grayscale) AND full colour."""
    th, tw = tpl.shape[:2]
    hh, hw = hay.shape[:2]
    if hh < th or hw < tw:
        return None
    ix, iy = int(tw * 0.22), int(th * 0.22)
    inner = np.ascontiguousarray(_gray(tpl)[iy:th - iy, ix:tw - ix])
    if inner.std() < 1:
        return None
    res = cv2.matchTemplate(_gray(hay), inner, cv2.TM_CCOEFF_NORMED)
    res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
    ys, xs = np.where(res >= shape_thr)
    best = None
    for k in np.argsort(-res[ys, xs])[:30]:
        x, y = int(xs[k]) - ix, int(ys[k]) - iy
        if x < 0 or y < 0 or x + tw > hw or y + th > hh:
            continue
        crop = np.ascontiguousarray(hay[y:y + th, x:x + tw])
        color = 1.0 - float(cv2.matchTemplate(crop, tpl, cv2.TM_SQDIFF_NORMED)[0, 0])
        if color >= color_thr:
            score = float(res[ys[k], xs[k]]) + color
            if best is None or score > best[1]:
                best = ((x, y, tw, th), score)
    return best


def _tight_button(hay: np.ndarray, rect: Rect) -> Rect:
    """Shrink a template-sized rect to the button's visible pixels."""
    x, y, w, h = rect
    crop = hay[y:y + h, x:x + w].astype(int)
    edge = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    around = np.median(edge, axis=0)                      # colour around the button
    diff = np.abs(crop - around[None, None, :]).max(axis=2) > 18
    ys, xs = np.where(diff)
    if len(xs) < 10:
        return rect
    return (x + int(xs.min()), y + int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def _mode_color(a: np.ndarray) -> np.ndarray:
    flat = a.reshape(-1, 3)
    if len(flat) > 60000:
        flat = flat[:: len(flat) // 60000]
    return np.array(Counter(map(tuple, flat)).most_common(1)[0][0], dtype=int)


def _contour_rects(mask: np.ndarray) -> list[Rect]:
    contours, _ = cv2.findContours(mask.astype(np.uint8) * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    return [tuple(int(v) for v in cv2.boundingRect(c)) for c in contours]


def _contains(outer: Rect, inner: Rect, margin: int = 2) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return ox + margin <= ix and oy + margin <= iy and ix + iw + margin <= ox + ow and iy + ih + margin <= oy + oh


def _round_blob(region: np.ndarray, fill: np.ndarray, min_size: int, max_size: int) -> Optional[Rect]:
    """Rightmost roughly-square blob that differs from the box's fill colour (the send button)."""
    diff = np.abs(region.astype(int) - fill[None, None, :]).max(axis=2) > 22
    diff = cv2.morphologyEx(diff.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    best = None
    for (x, y, w, h) in _contour_rects(diff):
        if not (min_size <= w <= max_size and min_size <= h <= max_size):
            continue
        if not 0.75 <= w / h <= 1.33:
            continue
        if best is None or x + w > best[0] + best[2]:
            best = (x, y, w, h)
    return best


def detect_chatgpt(img: Image.Image, templates: dict[str, Image.Image]) -> Detection:
    """`templates`: {"ready": PIL image, "idle": PIL image, ...}."""
    det = Detection()
    full = np.asarray(img.convert("RGB"), dtype=np.uint8)
    H, W = full.shape[:2]
    y0 = int(H * 0.45)                     # the chat box lives in the lower part of the window
    hay = np.ascontiguousarray(full[y0:])
    bg = _mode_color(hay)

    # -- 1. send button by picture ------------------------------------------------
    best = None
    for state, timg in templates.items():
        base = np.asarray(timg.convert("RGB"), dtype=np.uint8)
        for s in SCALES:
            tpl = base if s == 1.0 else cv2.resize(base, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            hit = match_button(hay, tpl)
            if hit and (best is None or hit[1] > best[1]):
                best = (hit[0], hit[1], state, s)
        if best and best[3] == 1.0 and best[1] > 1.9:
            break
    button = None
    if best:
        button = _tight_button(hay, best[0])
        det.button_state = best[2]
        det.notes.append(f"send button matched '{best[2]}' picture (scale {best[3]})")

    # -- 2. chat box = smallest non-background shape enclosing the button -----------
    mask = np.abs(hay.astype(int) - bg[None, None, :]).max(axis=2) > 6
    rects = _contour_rects(mask)
    box = None
    if button:
        bw = button[2]
        cands = [r for r in rects if _contains(r, button) and r[2] >= 3 * bw
                 and r[2] <= 0.99 * W and r[3] <= 0.5 * H]
        if cands:
            box = min(cands, key=lambda r: r[2] * r[3])
    if box is None:
        cands = [r for r in rects if 0.25 * W <= r[2] <= 0.98 * W and 36 <= r[3] <= 0.4 * H]
        if cands:
            box = max(cands, key=lambda r: (r[1] + r[3], r[2]))     # lowest, then widest
            det.notes.append("chat box found by shape (no button picture matched)")

    # -- 3. button fallback: rightmost round blob inside the chat box ----------------
    if box and not button:
        x, y, w, h = box
        inset = 4
        region = hay[y + inset:y + h - inset, x + inset:x + w - inset]
        fill = _mode_color(region)
        blob = _round_blob(region, fill, min_size=max(18, h // 6), max_size=max(40, min(90, h)))
        if blob:
            button = (blob[0] + x + inset, blob[1] + y + inset, blob[2], blob[3])
            det.notes.append("send button found as the rightmost round button in the chat box")

    if box:
        det.chat_box = (box[0], box[1] + y0, box[2], box[3])
    else:
        det.notes.append("chat box not found")
    if button:
        det.send_button = (button[0], button[1] + y0, button[2], button[3])
    else:
        det.notes.append("send button not found")
    return det


def detect_near(img: Image.Image, point: tuple[int, int], kind: str) -> Optional[Rect]:
    """Manual pick: the user clicked `point` (relative to img) on the chat box or the send button."""
    full = np.asarray(img.convert("RGB"), dtype=np.uint8)
    H, W = full.shape[:2]
    px, py = point
    if kind == "send_button":
        r = 60
        x0, y0 = max(0, px - r), max(0, py - r)
        region = full[y0:min(H, py + r), x0:min(W, px + r)]
        fill = _mode_color(region)
        diff = np.abs(region.astype(int) - fill[None, None, :]).max(axis=2) > 22
        diff = cv2.morphologyEx(diff.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
        lx, ly = px - x0, py - y0
        for (x, y, w, h) in sorted(_contour_rects(diff), key=lambda r: r[2] * r[3]):
            if x <= lx < x + w and y <= ly < y + h and 14 <= w <= 100 and 14 <= h <= 100:
                return (x + x0, y + y0, w, h)
        return (px - 18, py - 18, 36, 36)
    # chat box: smallest wide non-background shape around the click
    bg = _mode_color(full[int(H * 0.45):])
    mask = np.abs(full.astype(int) - bg[None, None, :]).max(axis=2) > 6
    cands = [r for r in _contour_rects(mask)
             if r[0] <= px < r[0] + r[2] and r[1] <= py < r[1] + r[3] and r[2] >= 150 and r[3] >= 30
             and r[3] <= 0.6 * H]
    if cands:
        return min(cands, key=lambda r: r[2] * r[3])
    return (max(0, px - 200), max(0, py - 30), 400, 60)


# ---------------------------------------------------------------------------------------------
# Locked positions: ChatGPT keeps its chat box horizontally centred and anchored to the bottom,
# so a position stored relative to the window's bottom-centre stays right when it is resized.
# ---------------------------------------------------------------------------------------------
def anchor(rect: Rect, win_w: int, win_h: int) -> tuple[float, int, int, int]:
    x, y, w, h = rect
    return (x + w / 2 - win_w / 2, y - win_h, w, h)


def resolve(anchored, win_w: int, win_h: int) -> Rect:
    dx, dy_bottom, w, h = anchored
    return (int(round(win_w / 2 + dx - w / 2)), int(win_h + dy_bottom), int(w), int(h))


def button_state_at(img: Image.Image, rect: Rect, templates: dict[str, Image.Image], pad: int = 14) -> str:
    """Which picture is showing at the (locked) send button: 'ready', 'idle' or 'other' (stop, grey...)."""
    full = np.asarray(img.convert("RGB"), dtype=np.uint8)
    H, W = full.shape[:2]
    x, y, w, h = rect
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
    region = np.ascontiguousarray(full[y0:y1, x0:x1])
    best = None
    for name, timg in templates.items():
        base = np.asarray(timg.convert("RGB"), dtype=np.uint8)
        for s in SCALES:
            tpl = base if s == 1.0 else cv2.resize(base, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            hit = match_button(region, tpl)
            if hit and (best is None or hit[1] > best[1]):
                best = (name, hit[1])
    return best[0] if best else "other"


def find_copy_buttons(img: Image.Image, tpl: Image.Image, max_y: int, threshold: float = 0.90) -> list[Rect]:
    """All places the code-block 'copy' icon appears above `max_y` (top of the chat box)."""
    full = np.asarray(img.convert("RGB"), dtype=np.uint8)
    hay = np.ascontiguousarray(full[:max(1, max_y)])
    base = np.asarray(tpl.convert("RGB"), dtype=np.uint8)
    found: list[tuple[Rect, float]] = []
    for s in SCALES:
        t = base if s == 1.0 else cv2.resize(base, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        th, tw = t.shape[:2]
        if hay.shape[0] < th or hay.shape[1] < tw:
            continue
        score = 1.0 - cv2.matchTemplate(hay, t, cv2.TM_SQDIFF_NORMED)
        ys, xs = np.where(score >= threshold)
        for k in np.argsort(-score[ys, xs])[:200]:
            x, y, sc = int(xs[k]), int(ys[k]), float(score[ys[k], xs[k]])
            if all(abs(x - r[0]) >= tw // 2 or abs(y - r[1]) >= th // 2 for r, _ in found):
                found.append(((x, y, tw, th), sc))
    return [r for r, _ in found]


def find_scroll_down(img: Image.Image, tpl: Image.Image, box: Rect, threshold: float = 0.62) -> Optional[Rect]:
    """ChatGPT's round "scroll to bottom" (down arrow) button, just above the chat box. Matched by SHAPE in
    gray (and in inverted gray, so the light theme's white button matches the dark one), at a few scales."""
    full = np.asarray(img.convert("RGB"), dtype=np.uint8)
    x, y, w, h = box
    top = max(0, y - 170)
    left, right = max(0, x - 40), min(full.shape[1], x + w + 40)
    band = full[top:max(top + 1, y), left:right]
    if band.size == 0:
        return None
    g = _gray(band)
    base = _gray(np.asarray(tpl.convert("RGB"), dtype=np.uint8))
    best = None
    for s in SCALES:
        t = base if s == 1.0 else cv2.resize(base, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        th, tw = t.shape[:2]
        if g.shape[0] < th or g.shape[1] < tw:
            continue
        for tt in (t, 255 - t):
            res = np.nan_to_num(cv2.matchTemplate(g, tt, cv2.TM_CCOEFF_NORMED), nan=0.0)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if mx >= threshold and (best is None or mx > best[1]):
                best = ((left + loc[0], top + loc[1], tw, th), mx)
    if best is None:
        return None
    r = best[0]
    cx = r[0] + r[2] / 2                                # it sits over the middle of the conversation column
    if abs(cx - (x + w / 2)) > max(80, w * 0.25):
        return None
    return r
