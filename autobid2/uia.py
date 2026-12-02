"""Read a Chrome page through Windows UI Automation (the accessibility API screen readers use).

Chrome exposes every button, link and label of the page with its name and on-screen position,
so Autobid can find "Upload resume" / "Attach" without image tricks.
"""
from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from typing import Any

try:
    import uiautomation as auto          # pip install uiautomation (Windows only)
except Exception:  # noqa: BLE001
    auto = None


@dataclass
class Node:
    type: str
    name: str
    rect: tuple[int, int, int, int]      # left, top, right, bottom (screen pixels)
    ctrl: Any = None


def available() -> bool:
    return auto is not None


def thread_init():
    """UI Automation needs COM initialised in the thread that uses it."""
    if auto is None:
        return contextlib.nullcontext()
    return auto.UIAutomationInitializerInThread()


def _rect(c) -> tuple[int, int, int, int]:
    r = c.BoundingRectangle
    return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def page_nodes(hwnd: int, budget: float = 12.0) -> list[Node]:
    """All named elements of the web page in the Chrome window `hwnd`, in document order."""
    if auto is None:
        raise RuntimeError("the 'uiautomation' package is not installed (run install.bat)")
    win = auto.ControlFromHandle(hwnd)
    doc = win.DocumentControl(searchDepth=20)
    if not doc.Exists(3, 0.3):
        return []
    nodes: list[Node] = []
    start = time.time()
    for c, _depth in auto.WalkControl(doc, includeTop=False, maxDepth=80):
        if time.time() - start > budget:
            break
        try:
            name = (c.Name or "").strip()
            if not name:
                continue
            nodes.append(Node(c.ControlTypeName, name, _rect(c), c))
        except Exception:  # noqa: BLE001 - elements can vanish while walking
            continue
    return nodes


def document_rect(hwnd: int):
    """Screen rect of the web page area of a Chrome window (None if unknown)."""
    if auto is None:
        return None
    doc = auto.ControlFromHandle(hwnd).DocumentControl(searchDepth=20)
    if not doc.Exists(1, 0.2):
        return None
    return _rect(doc)


def scroll_into_view(node: Node) -> bool:
    try:
        node.ctrl.GetScrollItemPattern().ScrollIntoView()
        return True
    except Exception:  # noqa: BLE001
        return False


def current_rect(node: Node) -> tuple[int, int, int, int]:
    try:
        return _rect(node.ctrl)
    except Exception:  # noqa: BLE001
        return node.rect
