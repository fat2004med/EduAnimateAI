"""Application configuration: data directory (D:\\EduAnimateAI by default) and user settings."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from eduanimate_core.utils import atomic_write_json, read_json

APP_NAME = "EduAnimate AI"
BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
LOCATION_FILE = BACKEND_DIR / "data_location.txt"  # written by setup.bat

SUBDIRS = ["Projects", "Uploads", "Extracted", "Scripts", "Audio", "Animations", "Videos", "Exports", "Backups",
           "Temp", "Logs", "Voices", "Tutorials"]

DEFAULT_SETTINGS = {
    "default_language": "en",
    "speaking_wpm": 140,
    "max_upload_mb": 50,
    "ocr_enabled": False,
    "ocr_language": "eng",
    "video": {"resolution": "720p", "aspect": "16:9", "fps": 25, "supersample": 2, "theme": "whiteboard", "title_card": True},
    "voice": {"voice_id": None, "speed": 1.0, "sentence_pause": 0.25},
    "section_pause": 0.7,
    "storage_min_free_gb": 5,
    "storage_warning_gb": 8,
    "ffmpeg_dir": "",
    "piper_exe": "",
    "export_dir": "",
    "custom_font_dir": "",
    "processing_mode": "local",
    "allow_silent_narration": True,
}


def resolve_data_dir() -> Path:
    env = os.environ.get("EDUANIMATE_DATA_DIR")
    if env:
        return Path(env)
    if LOCATION_FILE.exists():
        raw = LOCATION_FILE.read_bytes()
        try:
            p = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # written by cmd.exe in the OEM/ANSI code page
            import locale
            p = raw.decode(locale.getpreferredencoding(False), errors="replace")
        p = p.strip().strip('"')
        if p:
            return Path(p)
    if os.name == "nt" and os.path.exists("D:\\"):
        return Path("D:\\EduAnimateAI")
    return Path.home() / "EduAnimateAI"


DATA_DIR = resolve_data_dir()


def ensure_dirs() -> None:
    for d in SUBDIRS:
        (DATA_DIR / d).mkdir(parents=True, exist_ok=True)


def p(*parts: str) -> Path:
    return DATA_DIR.joinpath(*parts)


_lock = threading.Lock()


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        elif k in base:
            out[k] = v
    return out


def load_settings() -> dict:
    with _lock:
        return _merge(DEFAULT_SETTINGS, read_json(DATA_DIR / "settings.json", {}) or {})


def save_settings(new: dict) -> dict:
    with _lock:
        merged = _merge(_merge(DEFAULT_SETTINGS, read_json(DATA_DIR / "settings.json", {}) or {}), new)
        atomic_write_json(DATA_DIR / "settings.json", merged)
    apply_runtime_settings(merged)
    return merged


def apply_runtime_settings(s: dict | None = None) -> None:
    from eduanimate_core.fonts import set_custom_font_dir
    from eduanimate_core.video import set_ffmpeg_dir
    s = s or load_settings()
    set_ffmpeg_dir(s.get("ffmpeg_dir") or None)
    set_custom_font_dir(s.get("custom_font_dir") or None)
    from eduanimate_core.languages import set_lexicon_file
    set_lexicon_file(str(DATA_DIR / "Voices" / "roman_urdu_lexicon.json"))


def export_dir() -> Path:
    s = load_settings()
    d = Path(s["export_dir"]) if s.get("export_dir") else DATA_DIR / "Exports"
    d.mkdir(parents=True, exist_ok=True)
    return d
