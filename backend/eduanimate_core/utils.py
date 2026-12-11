"""Small shared helpers: hashing, text utilities, atomic JSON writes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Iterable

DEFAULT_WPM = 140  # beginner-friendly speaking rate

_SENT_RE = re.compile(r"(?<=[.!?۔।])\s+(?=[\"'(\[A-Z0-9؀-ۿऀ-ॿ])")


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def sha256_file(path: str | os.PathLike, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_hash(obj: Any) -> str:
    return sha256_text(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str))[:16]


def safe_filename(name: str, max_len: int = 80) -> str:
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"[^\w.\- ]+", "_", name, flags=re.UNICODE).strip(" ._")
    return (name or "file")[:max_len]


def clean_text(text: str) -> str:
    """Normalise whitespace, join hyphenated line breaks, drop control chars."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    parts = _SENT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or "", flags=re.UNICODE))


def estimate_duration(text: str, wpm: int = DEFAULT_WPM) -> float:
    words = word_count(text)
    return round(max(2.0, words / max(60, wpm) * 60.0 + 0.8), 2)


def truncate(text: str, n: int) -> str:
    text = text.strip()
    if len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0]
    return cut.rstrip(",;:") + "…"


def atomic_write_json(path: str | os.PathLike, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: str | os.PathLike, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def dedupe_keep_order(items: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for it in items:
        k = it.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(it.strip())
    return out


def ref_label(ref: dict) -> str:
    """Human readable label for a source reference dict."""
    doc = ref.get("document", "source")
    if ref.get("page"):
        return f"{doc}, p. {ref['page']}"
    if ref.get("slide"):
        return f"{doc}, slide {ref['slide']}"
    if ref.get("line"):
        return f"{doc}, line {ref['line']}"
    if ref.get("paragraph"):
        return f"{doc}, para {ref['paragraph']}"
    return doc


def merge_refs(refs: Iterable[dict], limit: int = 12) -> list[dict]:
    seen, out = set(), []
    for r in refs:
        key = (r.get("document"), r.get("page"), r.get("slide"), r.get("line"), r.get("paragraph"))
        if key not in seen:
            seen.add(key)
            out.append({k: v for k, v in r.items() if v is not None})
        if len(out) >= limit:
            break
    return out
