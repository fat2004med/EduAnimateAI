"""Font discovery and text measurement (shared by scene layout and rasteriser)."""
from __future__ import annotations

import os
import re
from functools import lru_cache

from PIL import ImageFont, features

_LATIN = {
    False: [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/Library/Fonts/Arial.ttf"],
    True: [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\calibrib.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf"],
}
_ARABIC = [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\tahoma.ttf",
           "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
_DEVANAGARI = [r"C:\Windows\Fonts\Nirmala.ttf", r"C:\Windows\Fonts\mangal.ttf",
               "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf", "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"]

_custom_dir: str | None = None


def set_custom_font_dir(path: str | None) -> None:
    global _custom_dir
    _custom_dir = path
    _find.cache_clear()
    get_font.cache_clear()


def script_of(text: str) -> str:
    if re.search(r"[\u0600-\u06FF]", text):
        return "arabic"
    if re.search(r"[\u0900-\u097F]", text):
        return "devanagari"
    return "latin"


@lru_cache(maxsize=16)
def _find(script: str, bold: bool) -> str | None:
    cands: list[str] = []
    if _custom_dir and os.path.isdir(_custom_dir):
        for fn in sorted(os.listdir(_custom_dir)):
            if fn.lower().endswith((".ttf", ".otf")):
                cands.append(os.path.join(_custom_dir, fn))
    if script == "arabic":
        cands += _ARABIC
    elif script == "devanagari":
        cands += _DEVANAGARI
    cands += _LATIN[bold] + _LATIN[False]
    # job-package fonts (cloud) and matplotlib's bundled DejaVu fonts as a last resort
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(here, "..", "required_assets", "fonts"), os.environ.get("EDUANIMATE_FONT_DIR", "")):
        if d and os.path.isdir(d):
            cands += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith((".ttf", ".otf"))]
    try:
        import matplotlib
        mpl = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
        cands.append(os.path.join(mpl, "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"))
    except Exception:  # noqa: BLE001
        pass
    for c in cands:
        if os.path.exists(c):
            return c
    return None


@lru_cache(maxsize=256)
def get_font(size: int, bold: bool = False, script: str = "latin"):
    path = _find(script, bold)
    size = max(6, int(size))
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def font_status() -> dict:
    return {
        "latin": _find("latin", False), "latin_bold": _find("latin", True),
        "arabic": _find("arabic", False), "devanagari": _find("devanagari", False),
        "complex_script_shaping": bool(features.check("raqm")),
    }


def text_width(text: str, size: int, bold: bool = False) -> float:
    f = get_font(size, bold, script_of(text))
    return f.getlength(text)


def wrap_text(text: str, size: int, max_width: float, bold: bool = False, max_lines: int | None = None) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if text_width(trial, size, bold) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "…", size, bold) > max_width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last + "…"
    return lines


def fit_text(text: str, max_width: float, max_lines: int, start: int, minimum: int, bold: bool = False) -> tuple[int, list[str]]:
    """Largest font size (<= start) at which text fits into max_lines lines."""
    size = start
    while size > minimum:
        lines = wrap_text(text, size, max_width, bold)
        if len(lines) <= max_lines:
            return size, lines
        size -= 2
    return minimum, wrap_text(text, minimum, max_width, bold, max_lines=max_lines)
