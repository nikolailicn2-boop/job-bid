"""Read and fill a web application form through Windows UI Automation (Chrome's accessibility tree).

read_form()  -> every field: label, type, options, required, current value (nothing is changed,
                except dropdowns are briefly opened to read their options).
fill_field() -> types / clicks / selects one answer the way a person would (paste, click), so
                modern sites (React etc.) register the change.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

import pyautogui
import pyperclip

from .form_logic import Field
from .uia import auto

SKIP_EDIT = re.compile(r"search|filter|captcha", re.I)
MAX_LABEL = 160


def _name(c) -> str:
    try:
        return (c.Name or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _rect(c):
    r = c.BoundingRectangle
    return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def _value(c) -> str:
    try:
        return c.GetValuePattern().Value or ""
    except Exception:  # noqa: BLE001
        return ""


def _required(c, label: str) -> bool:
    try:
        if c.GetPropertyValue(30025):            # UIA_IsRequiredForFormPropertyId
            return True
    except Exception:  # noqa: BLE001
        pass
    return "*" in label or "required" in label.lower()


def _selected(c) -> bool:
    try:
        return bool(c.GetSelectionItemPattern().IsSelected)
    except Exception:  # noqa: BLE001
        return False


def _toggled(c) -> bool:
    try:
        return c.GetTogglePattern().ToggleState == 1
    except Exception:  # noqa: BLE001
        return False


def _clean(label: str) -> str:
    label = re.sub(r"\s+", " ", label or "").strip()
    return label[:MAX_LABEL]


def _document(hwnd: int):
    if auto is None:
        raise RuntimeError("the 'uiautomation' package is not installed (run install.bat)")
    doc = auto.ControlFromHandle(hwnd).DocumentControl(searchDepth=20)
    if not doc.Exists(3, 0.3):
        raise RuntimeError("Chrome did not expose the page (open chrome://accessibility and turn on "
                           "'Web accessibility')")
    return doc


def _options_of(combo) -> list[tuple[str, Any]]:
    """Options of a dropdown: from its own children, or by opening it briefly."""
    def items(root):
        out = []
        for c, _d in auto.WalkControl(root, includeTop=False, maxDepth=6):
            if c.ControlTypeName == "ListItemControl" and _name(c):
                out.append((_name(c), c))
        return out
    opts = items(combo)
    if opts:
        return opts
    try:
        combo.GetExpandCollapsePattern().Expand()
        time.sleep(0.5)
        opts = items(combo)
        if not opts:                                       # custom dropdowns render the list elsewhere
            top = _rect(combo)[3]
            doc = combo.GetParentControl()
            for _ in range(8):
                if doc is None or doc.ControlTypeName == "DocumentControl":
                    break
                doc = doc.GetParentControl()
            if doc is not None:
                for c, _d in auto.WalkControl(doc, includeTop=False, maxDepth=80):
                    if c.ControlTypeName == "ListItemControl" and _name(c):
                        r = _rect(c)
                        if top - 40 <= r[1] <= top + 700:
                            opts.append((_name(c), c))
        combo.GetExpandCollapsePattern().Collapse()
    except Exception:  # noqa: BLE001
        pyautogui.press("esc")
    return opts


def read_form(hwnd: int, budget: float = 25.0, read_dropdowns: bool = True) -> list[Field]:
    doc = _document(hwnd)
    fields: list[Field] = []
    groups: dict[tuple, Field] = {}                       # (kind, group label) -> radio/checkbox group
    ancestors: list[tuple[int, str, str]] = []           # (depth, type, name)
    prev_text = ""
    start = time.time()
    for c, depth in auto.WalkControl(doc, includeTop=False, maxDepth=80):
        if time.time() - start > budget:
            break
        while ancestors and ancestors[-1][0] >= depth:
            ancestors.pop()
        t = c.ControlTypeName
        name = _name(c)
        ancestors.append((depth, t, name))
        group_label = next((n for d, ty, n in reversed(ancestors[:-1])
                            if n and ty in ("GroupControl", "ListControl", "CustomControl") and len(n) <= MAX_LABEL), "")
        if t == "TextControl" and name and len(name) <= MAX_LABEL:
            prev_text = name
            continue
        if t == "EditControl":
            label = _clean(name or prev_text)
            if not label or SKIP_EDIT.search(label):
                continue
            try:
                if c.GetValuePattern().IsReadOnly:
                    continue
            except Exception:  # noqa: BLE001
                pass
            l, tp, r, b = _rect(c)
            kind = "textarea" if b - tp > 60 else "text"
            fields.append(Field(len(fields), kind, label, [], _required(c, label), _value(c), {"ctrl": c}))
        elif t == "ComboBoxControl":
            label = _clean(name or prev_text)
            if not label or SKIP_EDIT.search(label):
                continue
            opts = _options_of(c) if read_dropdowns else []
            names = [o for o, _ in opts if o.lower() not in ("select...", "select", "--", "please select")]
            fields.append(Field(len(fields), "select", label, list(dict.fromkeys(names)), _required(c, label),
                                _value(c) or "", {"ctrl": c}))
        elif t in ("RadioButtonControl", "CheckBoxControl") and name:
            kind = "radio" if t == "RadioButtonControl" else "checkbox_group"
            qlabel = _clean(group_label or prev_text)
            key = (kind, qlabel)
            g = groups.get(key)
            if g is None:
                g = Field(len(fields), kind, qlabel or name, [], False, [] if kind == "checkbox_group" else "",
                          {"options": {}})
                groups[key] = g
                fields.append(g)
            g.options.append(name)
            g.refs["options"][name] = c
            g.required = g.required or _required(c, qlabel)
            on = _selected(c) if kind == "radio" else _toggled(c)
            if on:
                if kind == "radio":
                    g.value = name
                else:
                    g.value.append(name)
    # a "group" with one checkbox is a single yes/no checkbox labelled by the box itself
    for f in fields:
        if f.kind == "checkbox_group" and len(f.options) == 1:
            only = f.options[0]
            f.kind = "checkbox"
            f.label = _clean(only if len(only) > 3 else f"{f.label} {only}")
            f.refs = {"ctrl": f.refs["options"][only]}
            f.value = bool(f.value)
            f.options = []
    return fields


# ------------------------------------------------------------------------------------- filling
def _click(c, sleep: float = 0.25):
    try:
        c.GetScrollItemPattern().ScrollIntoView()
        time.sleep(0.25)
    except Exception:  # noqa: BLE001
        pass
    l, t, r, b = _rect(c)
    pyautogui.click((l + r) // 2, (t + b) // 2)
    time.sleep(sleep)


def _paste(text: str):
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.hotkey("ctrl", "v")


def fill_field(f: Field, value: Any) -> str:
    """Put `value` into field `f`. Returns a short description of what was done."""
    if f.kind in ("text", "textarea"):
        _click(f.refs["ctrl"])
        _paste(str(value))
        pyautogui.press("tab")
        return "typed"
    if f.kind == "checkbox":
        c = f.refs["ctrl"]
        if _toggled(c) != bool(value):
            _click(c)
        return "checked" if value else "unchecked"
    if f.kind == "radio":
        c = f.refs["options"].get(value)
        if c is None:
            raise ValueError(f"option {value!r} not found")
        _click(c)
        return f"selected {value!r}"
    if f.kind in ("checkbox_group", "listbox"):
        want = set(value if isinstance(value, list) else [value])
        for opt, c in f.refs["options"].items():
            if _toggled(c) != (opt in want):
                _click(c)
        return "checked " + ", ".join(sorted(want))
    if f.kind == "select":
        c = f.refs["ctrl"]
        _click(c, 0.5)                                    # opens the dropdown
        for name, item in _options_of_open(c):
            if name == value:
                _click(item, 0.3)
                return f"selected {value!r}"
        _paste(str(value))                                # searchable dropdowns: type, then Enter
        time.sleep(0.4)
        pyautogui.press("enter")
        return f"typed {value!r} + Enter"
    raise ValueError(f"cannot fill a {f.kind}")


def _options_of_open(combo) -> list[tuple[str, Any]]:
    out = []
    for c, _d in auto.WalkControl(combo, includeTop=False, maxDepth=6):
        if c.ControlTypeName == "ListItemControl" and _name(c):
            out.append((_name(c), c))
    if out:
        return out
    top = _rect(combo)[3]
    root = combo.GetTopLevelControl()
    for c, _d in auto.WalkControl(root, includeTop=False, maxDepth=80):
        if c.ControlTypeName == "ListItemControl" and _name(c):
            r = _rect(c)
            if top - 40 <= r[1] <= top + 700 and r[2] > r[0]:
                out.append((_name(c), c))
    return out
