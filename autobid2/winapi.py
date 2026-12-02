"""Win32 helpers (ctypes only)."""
from __future__ import annotations

import ctypes
import sys
import time
from dataclasses import dataclass
from typing import Optional

IS_WINDOWS = sys.platform == "win32"
CHROMIUM_CLASS = "Chrome_WidgetWin_1"


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str = ""

    @property
    def is_chromium(self) -> bool:
        return self.class_name == CHROMIUM_CLASS


if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:
        dwmapi = None
    HWND = wintypes.HWND
    LONG_PTR = ctypes.c_ssize_t

    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = HWND
    user32.GetAncestor.argtypes = [HWND, wintypes.UINT]
    user32.GetAncestor.restype = HWND
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.IsWindow.argtypes = [HWND]
    user32.IsWindowVisible.argtypes = [HWND]
    user32.IsIconic.argtypes = [HWND]
    user32.GetWindowTextLengthW.argtypes = [HWND]
    user32.GetWindowTextW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetForegroundWindow.restype = HWND
    user32.GetWindow.argtypes = [HWND, wintypes.UINT]
    user32.GetWindow.restype = HWND
    user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.UINT]
    user32.SetWindowDisplayAffinity.argtypes = [HWND, wintypes.DWORD]
    user32.SetForegroundWindow.argtypes = [HWND]
    user32.BringWindowToTop.argtypes = [HWND]
    user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    if hasattr(user32, "GetWindowLongPtrW"):
        _get_long, _set_long = user32.GetWindowLongPtrW, user32.SetWindowLongPtrW
    else:  # 32-bit Python
        _get_long, _set_long = user32.GetWindowLongW, user32.SetWindowLongW
    _get_long.argtypes = [HWND, ctypes.c_int]
    _get_long.restype = LONG_PTR
    _set_long.argtypes = [HWND, ctypes.c_int, LONG_PTR]
    _set_long.restype = LONG_PTR

GA_ROOT = 2
GW_HWNDPREV = 3
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x1, 0x2, 0x10, 0x200
HWND_TOP = 0
WDA_EXCLUDEFROMCAPTURE = 0x11
DWMWA_EXTENDED_FRAME_BOUNDS = 9
VK_LBUTTON, VK_ESCAPE = 0x01, 0x1B


def enable_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    for attempt in (
        lambda: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)),
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),
        lambda: ctypes.windll.user32.SetProcessDPIAware(),
    ):
        try:
            if attempt():
                return
        except Exception:  # noqa: BLE001
            continue


def _text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_info(hwnd: int) -> Optional[WindowInfo]:
    if not is_window(hwnd):
        return None
    return WindowInfo(int(hwnd), _text(hwnd), _class(hwnd))


def is_window(hwnd: int) -> bool:
    return bool(IS_WINDOWS and hwnd and user32.IsWindow(hwnd))


def is_showing(hwnd: int) -> bool:
    return is_window(hwnd) and bool(user32.IsWindowVisible(hwnd)) and not user32.IsIconic(hwnd)


def foreground() -> int:
    return int(user32.GetForegroundWindow() or 0) if IS_WINDOWS else 0


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def key_down(vk: int) -> bool:
    return bool(IS_WINDOWS and user32.GetAsyncKeyState(vk) & 0x8000)


def root_window_at(x: int, y: int) -> int:
    h = user32.WindowFromPoint(wintypes.POINT(x, y))
    if not h:
        return 0
    return int(user32.GetAncestor(h, GA_ROOT) or h)


def visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of what is actually drawn - without Windows 10/11's
    invisible resize borders that GetWindowRect includes."""
    r = wintypes.RECT()
    if dwmapi is not None:
        if dwmapi.DwmGetWindowAttribute(HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                        ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top, r.right, r.bottom
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        raise RuntimeError("window no longer exists")
    return r.left, r.top, r.right, r.bottom


def make_overlay_window(hwnd: int) -> bool:
    """Click-through, never-activated, no taskbar button, hidden from screen captures.
    Returns True if it is excluded from captures (Windows 10 2004+)."""
    style = _get_long(hwnd, GWL_EXSTYLE)
    _set_long(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    try:
        return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:  # noqa: BLE001
        return False


def place_just_above(overlay: int, target: int, skip: set[int]) -> None:
    """Put `overlay` directly above `target` in the z-order (so other windows that cover the
    target also cover its rectangle)."""
    prev = user32.GetWindow(target, GW_HWNDPREV)
    if prev and int(prev) == overlay:
        return                                   # already directly above the target
    guard = 0
    while prev and int(prev) in skip and guard < 50:
        prev = user32.GetWindow(prev, GW_HWNDPREV)
        guard += 1
    after = prev if prev else HWND_TOP
    user32.SetWindowPos(overlay, after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)


def activate(hwnd: int, timeout: float = 2.0) -> bool:
    if not is_window(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
        time.sleep(0.25)
    end = time.time() + timeout
    while time.time() < end:
        if foreground() == hwnd:
            return True
        fg = foreground()
        cur = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg_tid and fg_tid != cur and user32.AttachThreadInput(cur, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur, fg_tid, False)
        time.sleep(0.15)
    return foreground() == hwnd


# ---------------------------------------------------------------- Windows file dialog ("Open")
def window_pid(hwnd: int) -> int:
    if not is_window(hwnd):
        return 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def file_dialogs(pid: int) -> list[int]:
    """Visible standard dialogs (class #32770, e.g. Chrome's "Open" file window) of process `pid`."""
    if not IS_WINDOWS:
        return []
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)

    def cb(hwnd, _lp):
        if hwnd and user32.IsWindowVisible(hwnd) and _class(hwnd) == "#32770" and window_pid(hwnd) == pid:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(proc(cb), 0)
    return found


def dialog_open(hwnd: int) -> bool:
    return is_window(hwnd) and bool(user32.IsWindowVisible(hwnd))


# ------------------------------------------- inside the "Open" file window: File name box + Open button
WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, BM_CLICK = 0x000C, 0x000D, 0x000E, 0x00F5
FILENAME_COMBO_ID, OPEN_BUTTON_ID = 1148, 1

if IS_WINDOWS:
    user32.EnumChildWindows.argtypes = [HWND, ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM),
                                        wintypes.LPARAM]
    user32.GetDlgCtrlID.argtypes = [HWND]
    user32.GetParent.argtypes = [HWND]
    user32.GetParent.restype = HWND
    user32.SendMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = LONG_PTR


def _children(hwnd: int) -> list[int]:
    out: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)

    def cb(h, _lp):
        out.append(int(h))
        return True

    user32.EnumChildWindows(hwnd, proc(cb), 0)
    return out


def _filename_edit(dlg: int) -> int:
    """The Edit control of the dialog's 'File name' box (inside ComboBoxEx32 id 1148)."""
    for h in _children(dlg):
        if _class(h) != "Edit":
            continue
        p, depth = h, 0
        while p and int(p) != dlg and depth < 6:
            if user32.GetDlgCtrlID(p) == FILENAME_COMBO_ID:
                return h
            p = user32.GetParent(p)
            depth += 1
    return 0


def _open_button(dlg: int) -> int:
    for h in _children(dlg):
        if _class(h) == "Button" and user32.GetDlgCtrlID(h) == OPEN_BUTTON_ID and user32.IsWindowVisible(h):
            return h
    return 0


def dialog_set_filename(dlg: int, text: str) -> bool:
    edit = _filename_edit(dlg)
    if not edit:
        return False
    buf = ctypes.create_unicode_buffer(text)
    user32.SendMessageW(edit, WM_SETTEXT, 0, ctypes.cast(buf, ctypes.c_void_p).value)
    return True


def dialog_get_filename(dlg: int) -> str:
    edit = _filename_edit(dlg)
    if not edit:
        return ""
    n = int(user32.SendMessageW(edit, WM_GETTEXTLENGTH, 0, 0))
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.SendMessageW(edit, WM_GETTEXT, n + 1, ctypes.cast(buf, ctypes.c_void_p).value)
    return buf.value


def dialog_open_button_rect(dlg: int):
    """Screen rect (l, t, r, b) of the dialog's Open button, or None."""
    btn = _open_button(dlg)
    if not btn:
        return None
    r = wintypes.RECT()
    user32.GetWindowRect(btn, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def dialog_press_open(dlg: int) -> bool:
    btn = _open_button(dlg)
    if not btn:
        return False
    user32.SendMessageW(btn, BM_CLICK, 0, 0)
    return True


# ---------------------------------------------------- finding the "Open" file window (any process)
GW_OWNER = 4


def owner_of(hwnd: int) -> int:
    return int(user32.GetWindow(hwnd, GW_OWNER) or 0) if is_window(hwnd) else 0


def all_dialogs() -> list[int]:
    """Every visible standard dialog window (#32770) on the desktop, whatever process owns it.
    (Chrome opens its file window from a separate helper process, not the browser window's own.)"""
    if not IS_WINDOWS:
        return []
    import os
    me = os.getpid()
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)

    def cb(hwnd, _lp):
        if hwnd and user32.IsWindowVisible(hwnd) and _class(hwnd) == "#32770" and window_pid(hwnd) != me:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(proc(cb), 0)
    return found


def pick_file_dialog(candidates: list[int], browser_hwnd: int) -> int:
    """The new dialog that belongs to the browser: owned by it > same process > in front > any."""
    if not candidates:
        return 0
    pid = window_pid(browser_hwnd)
    fg = foreground()

    def rank(h):
        if owner_of(h) == browser_hwnd:
            return 0
        if window_pid(h) == pid:
            return 1
        if h == fg:
            return 2
        return 3
    return sorted(candidates, key=rank)[0]


def describe(hwnd: int) -> str:
    info = window_info(hwnd)
    if not info:
        return "no window"
    return f"“{info.title}” (class {info.class_name}, process {window_pid(hwnd)})"
