"""Find the JSON that ChatGPT generated inside copied text.

Works on:
  * raw JSON (copied with "copy last code block"),
  * Markdown with ```json fenced blocks (copied with "copy last response"),
  * a whole page of text (Ctrl+A on the chat) - the LAST JSON object wins.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*\r?\n(.*?)```", re.S)


@dataclass
class JsonHit:
    obj: Any
    raw: str
    source: str  # "whole" | "fenced" | "scan"

    def summary(self) -> str:
        if isinstance(self.obj, dict):
            return f"object with {len(self.obj)} key(s)"
        if isinstance(self.obj, list):
            return f"array with {len(self.obj)} item(s)"
        return type(self.obj).__name__


def _clean(text: str) -> str:
    return text.replace("﻿", "").replace(" ", " ").strip()


def _loads(s: str):
    try:
        return True, json.loads(s)
    except (ValueError, TypeError):
        return False, None


def _is_container(obj: Any) -> bool:
    return isinstance(obj, (dict, list)) and len(obj) > 0


def _scan(text: str) -> list[JsonHit]:
    """Return every top-level JSON object/array embedded in free text."""
    dec = json.JSONDecoder()
    hits: list[JsonHit] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] in "{[":
            try:
                obj, end = dec.raw_decode(text, i)
            except ValueError:
                i += 1
                continue
            if _is_container(obj):
                hits.append(JsonHit(obj, text[i:end], "scan"))
                i = end
                continue
        i += 1
    return hits


def _looks_like_data(obj: Any) -> bool:
    return isinstance(obj, dict) or (isinstance(obj, list) and any(isinstance(x, (dict, list)) for x in obj))


def extract_json(text: Optional[str]) -> Optional[JsonHit]:
    if not text:
        return None
    text = _clean(text)

    ok, obj = _loads(text)
    if ok and _is_container(obj):
        return JsonHit(obj, text, "whole")

    for m in reversed(list(_FENCE.finditer(text))):
        raw = m.group(2).strip()
        ok, obj = _loads(raw)
        if ok and _is_container(obj):
            return JsonHit(obj, raw, "fenced")

    hits = _scan(text)
    if not hits:
        return None
    rich = [h for h in hits if _looks_like_data(h.obj)]
    return (rich or hits)[-1]


def format_json(hit: JsonHit, mode: str = "original") -> str:
    if mode == "pretty":
        return json.dumps(hit.obj, ensure_ascii=False, indent=2)
    if mode == "compact":
        return json.dumps(hit.obj, ensure_ascii=False, separators=(",", ":"))
    return hit.raw.strip()


def complete_json(text: Optional[str]) -> Optional[JsonHit]:
    """The newest answer's JSON from text selected with the mouse - only if the selection holds ALL of it.
    A selection that starts inside the JSON still contains valid inner objects; those are refused: after
    the chosen JSON there must be no closing } or ] (they would belong to an object that began earlier)."""
    if not text:
        return None
    text = _clean(text)
    ok, obj = _loads(text)
    if ok and _is_container(obj):
        return JsonHit(obj, text, "whole")
    hits = [h for h in _scan(text) if _looks_like_data(h.obj)]
    if not hits:
        return None
    best = hits[-1]                                  # the LAST one: the newest answer (earlier ones come before it)
    end = text.rfind(best.raw) + len(best.raw)
    if re.search(r"[}\]]", text[end:]):
        return None
    return best


def json_key(obj: Any) -> str:
    """Same JSON -> same key (spacing and key order do not matter)."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
