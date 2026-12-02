"""Read the words on the screen with Windows' built-in OCR (Windows.Media.Ocr, Windows 10/11).

pip packages (installed by install.bat):
    winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Graphics.Imaging
    winrt-Windows.Storage winrt-Windows.Storage.Streams winrt-Windows.Foundation
    winrt-Windows.Foundation.Collections winrt-Windows.Globalization
(the older all-in-one `winsdk` package works too).
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import threading
from dataclasses import dataclass, field

from PIL import Image

_NS = None
try:
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage import FileAccessMode, StorageFile
    _NS = "winrt"
except Exception:  # noqa: BLE001
    try:
        from winsdk.windows.graphics.imaging import BitmapDecoder  # type: ignore
        from winsdk.windows.media.ocr import OcrEngine  # type: ignore
        from winsdk.windows.storage import FileAccessMode, StorageFile  # type: ignore
        _NS = "winsdk"
    except Exception:  # noqa: BLE001
        OcrEngine = None


@dataclass
class Word:
    text: str
    rect: tuple[int, int, int, int]       # left, top, right, bottom (pixels of the given image)


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (min(w.rect[0] for w in self.words), min(w.rect[1] for w in self.words),
                max(w.rect[2] for w in self.words), max(w.rect[3] for w in self.words))


def available() -> bool:
    return OcrEngine is not None


def _engine():
    eng = OcrEngine.try_create_from_user_profile_languages()
    if eng is None:
        try:
            if _NS == "winrt":
                from winrt.windows.globalization import Language
            else:
                from winsdk.windows.globalization import Language  # type: ignore
            eng = OcrEngine.try_create_from_language(Language("en-US"))
        except Exception:  # noqa: BLE001
            eng = None
    if eng is None:
        raise RuntimeError("Windows OCR has no language installed (Settings → Language → add English)")
    return eng


async def _recognize_file(path: str):
    f = await StorageFile.get_file_from_path_async(path)
    stream = await f.open_async(FileAccessMode.READ)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    return await _engine().recognize_async(bitmap)


def recognize(img: Image.Image) -> list[Line]:
    """OCR an image. Small screens are enlarged 2x first (Windows OCR reads small UI text better)."""
    if OcrEngine is None:
        raise RuntimeError("Windows OCR is not available (run install.bat)")
    scale = 2 if img.height < 1400 else 1
    big = img.convert("RGB")
    if scale > 1:
        big = big.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    fd, path = tempfile.mkstemp(suffix=".png", prefix="autobid_ocr_")
    os.close(fd)
    big.save(path)
    box: dict = {}

    def work():                       # own thread: keeps WinRT apart from the run thread's COM setup
        try:
            box["result"] = asyncio.run(_recognize_file(path))
        except Exception as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(30)
    try:
        os.remove(path)
    except OSError:
        pass
    if "error" in box:
        raise RuntimeError(f"Windows OCR failed: {box['error']}")
    if "result" not in box:
        raise RuntimeError("Windows OCR timed out")
    lines: list[Line] = []
    for ln in box["result"].lines:
        words = []
        for w in ln.words:
            r = w.bounding_rect
            words.append(Word(w.text, (int(r.x / scale), int(r.y / scale),
                                       int((r.x + r.width) / scale), int((r.y + r.height) / scale))))
        if words:
            lines.append(Line(words))
    lines.sort(key=lambda l: (l.rect[1], l.rect[0]))
    return lines
