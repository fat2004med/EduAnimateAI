"""Per-project folder layout on the data drive, disk monitoring and safe file access."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from fastapi import HTTPException

from .config import DATA_DIR, load_settings


def project_paths(pid: str) -> dict[str, Path]:
    return {
        "project": DATA_DIR / "Projects" / pid,
        "uploads": DATA_DIR / "Uploads" / pid,
        "extracted": DATA_DIR / "Extracted" / pid,
        "scripts": DATA_DIR / "Scripts" / pid,
        # pipeline layout (see eduanimate_core.pipeline.DIR_KEYS)
        "audio": DATA_DIR / "Audio" / pid,
        "scenes": DATA_DIR / "Animations" / pid / "scenes",
        "render_cache": DATA_DIR / "Animations" / pid / "render_cache",
        "videos": DATA_DIR / "Videos" / pid / "chapters",
        "subtitles": DATA_DIR / "Videos" / pid / "subtitles",
        "final": DATA_DIR / "Videos" / pid / "final",
        "tmp": DATA_DIR / "Temp" / pid,
        "imports": DATA_DIR / "Projects" / pid / "imports",
    }


def pipeline_dirs(pid: str) -> dict[str, str]:
    pp = project_paths(pid)
    return {k: str(pp[k]) for k in ("audio", "scenes", "render_cache", "videos", "subtitles", "final", "tmp")}


def folder_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def disk_free_gb(path: Path | str = DATA_DIR) -> float:
    try:
        return round(shutil.disk_usage(str(path)).free / 1e9, 2)
    except OSError:
        return -1.0


def storage_report() -> dict:
    s = load_settings()
    usage = {}
    for sub in ("Projects", "Uploads", "Extracted", "Scripts", "Audio", "Animations", "Videos", "Exports", "Backups", "Temp", "Logs", "Voices", "Tutorials"):
        usage[sub] = round(folder_size(DATA_DIR / sub) / 1e6, 1)
    try:
        du = shutil.disk_usage(str(DATA_DIR))
        disk = {"total_gb": round(du.total / 1e9, 1), "free_gb": round(du.free / 1e9, 1), "used_gb": round(du.used / 1e9, 1)}
    except OSError:
        disk = {"total_gb": None, "free_gb": None, "used_gb": None}
    free = disk["free_gb"] or 0
    level = "ok"
    if free < s["storage_min_free_gb"]:
        level = "critical"
    elif free < s["storage_warning_gb"]:
        level = "warning"
    sysdrive = None
    if os.name == "nt":
        try:
            du = shutil.disk_usage("C:\\")
            sysdrive = {"path": "C:\\", "free_gb": round(du.free / 1e9, 1), "total_gb": round(du.total / 1e9, 1)}
        except OSError:
            pass
    return {"data_dir": str(DATA_DIR), "disk": disk, "system_drive": sysdrive, "usage_mb": usage,
            "app_total_mb": round(sum(usage.values()), 1), "level": level,
            "min_free_gb": s["storage_min_free_gb"], "warning_gb": s["storage_warning_gb"]}


def cleanup_temp(older_than_hours: float = 0) -> dict:
    """Delete temporary files only (never documents or completed videos)."""
    removed, freed = 0, 0
    cutoff = time.time() - older_than_hours * 3600
    temp = DATA_DIR / "Temp"
    for root, _, files in os.walk(temp):
        for f in files:
            fp = os.path.join(root, f)
            try:
                if os.path.getmtime(fp) <= cutoff:
                    freed += os.path.getsize(fp)
                    os.remove(fp)
                    removed += 1
            except OSError:
                pass
    # partial render outputs left by interrupted runs
    for pattern_root in (DATA_DIR / "Animations", DATA_DIR / "Videos"):
        for fp in pattern_root.rglob("*.part.mp4"):
            try:
                freed += fp.stat().st_size
                fp.unlink()
                removed += 1
            except OSError:
                pass
    return {"files_removed": removed, "freed_mb": round(freed / 1e6, 1)}


def safe_data_path(rel_or_abs: str) -> Path:
    """Resolve a path and make sure it is inside the data directory (or the export dir)."""
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = DATA_DIR / p
    p = p.resolve()
    roots = [DATA_DIR.resolve()]
    s = load_settings()
    if s.get("export_dir"):
        roots.append(Path(s["export_dir"]).resolve())
    if not any(r == p or r in p.parents for r in roots):
        raise HTTPException(403, "Access outside the data directory is not allowed")
    if not p.exists() or not p.is_file():
        raise HTTPException(404, "File not found")
    return p


def rel(p: str | Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(DATA_DIR.resolve())).replace("\\", "/")
    except ValueError:
        return str(p)
