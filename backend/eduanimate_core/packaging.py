"""Cloud job export (local -> notebook) and result import (notebook -> local).

Security rules for any ZIP we read:
  * no absolute paths, drive letters, '..' components or symlinks
  * only whitelisted file extensions; executables/scripts are rejected
  * size, entry-count and compression-ratio limits (zip-bomb protection)
  * content sniffing for MP4/WAV/JSON/SRT
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import stat
import time
import zipfile
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .script_schema import validate_script

JOB_FORMAT = "eduanimate-job"
RESULT_FORMAT = "eduanimate-result"
FORMAT_VERSION = "1.0"

RESULT_ALLOWED_EXT = {".json", ".wav", ".mp4", ".srt", ".txt", ".log", ".svg", ".png", ".md"}
JOB_ALLOWED_EXT = {".json", ".txt", ".md", ".ttf", ".otf", ".png", ".svg", ".onnx", ".wav"}
FORBIDDEN_EXT = {".exe", ".dll", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".scr",
                 ".lnk", ".py", ".pyc", ".pyw", ".sh", ".jar", ".hta", ".cpl", ".reg", ".ipynb", ".so", ".dylib"}
MAX_ENTRIES = 5000
MAX_TOTAL_BYTES = 12 * 1024 ** 3
MAX_FILE_BYTES = 6 * 1024 ** 3
MAX_RATIO = 1000


class PackageError(Exception):
    pass


# ------------------------------------------------------------------ safety
def check_member_name(name: str) -> str:
    if not name or "\x00" in name:
        raise PackageError("Empty or invalid file name in ZIP")
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        raise PackageError(f"Absolute path not allowed in ZIP: {name}")
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PackageError(f"Path traversal attempt in ZIP: {name}")
    return "/".join(parts)


def inspect_zip(zip_path: str, allowed_ext: set[str]) -> list[zipfile.ZipInfo]:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise PackageError(f"Not a valid ZIP file: {e}") from e
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise PackageError("ZIP contains too many files")
        total = 0
        bad = zf.testzip()
        if bad:
            raise PackageError(f"Corrupted file inside ZIP: {bad}")
        for info in infos:
            name = check_member_name(info.filename)
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise PackageError(f"Symbolic links are not allowed: {info.filename}")
            ext = posixpath.splitext(name)[1].lower()
            if ext in FORBIDDEN_EXT:
                raise PackageError(f"Executable or script files are not allowed: {info.filename}")
            if ext not in allowed_ext:
                raise PackageError(f"Unexpected file type '{ext}' in ZIP: {info.filename}")
            if info.file_size > MAX_FILE_BYTES:
                raise PackageError(f"File too large: {info.filename}")
            if info.compress_size and info.file_size > 50 * 1024 ** 2 and info.file_size / info.compress_size > MAX_RATIO:
                raise PackageError(f"Suspicious compression ratio (possible zip bomb): {info.filename}")
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise PackageError("ZIP is too large when extracted")
        return infos


def safe_extract(zip_path: str, dest: str, allowed_ext: set[str]) -> list[str]:
    infos = inspect_zip(zip_path, allowed_ext)
    dest_p = Path(dest).resolve()
    dest_p.mkdir(parents=True, exist_ok=True)
    out = []
    with zipfile.ZipFile(zip_path) as zf:
        for info in infos:
            if info.is_dir():
                continue
            rel = check_member_name(info.filename)
            target = (dest_p / rel).resolve()
            if dest_p not in target.parents and target != dest_p:
                raise PackageError(f"Unsafe path: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            out.append(rel)
    return out


def sniff_file(path: str) -> str | None:
    """Return an error message if the file content doesn't match its extension."""
    ext = Path(path).suffix.lower()
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        if ext == ".mp4" and head[4:8] != b"ftyp":
            return "not a valid MP4 file"
        if ext == ".wav" and not (head[:4] == b"RIFF" and head[8:12] == b"WAVE"):
            return "not a valid WAV file"
        if ext == ".json":
            with open(path, "r", encoding="utf-8") as f:
                json.load(f)
        if ext in (".srt", ".txt", ".md", ".log"):
            with open(path, "rb") as f:
                if b"\x00" in f.read(65536):
                    return "text file contains binary data"
        if ext == ".png" and head[:8] != b"\x89PNG\r\n\x1a\n":
            return "not a valid PNG file"
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        return f"unreadable: {e}"
    return None


# ------------------------------------------------------------------ export
def create_job_package(out_zip: str, project: dict, settings: dict, documents: list[dict], chapters: list[dict],
                       scripts: dict[str, dict], scenes: dict[str, list] | None = None,
                       assets: list[tuple[str, str]] | None = None, voice_profile: dict | None = None) -> dict:
    """project: {id,name,language,description}; documents: extraction results (blocks+refs);
    chapters: [{chapter_id,title,order,blocks,source_references,script_status}]; scripts: chapter_id->script.
    assets: [(arcname, local_path)] — only explicitly authorised files (e.g. fonts)."""
    job_id = f"job_{time.strftime('%Y%m%d_%H%M%S')}"
    manifest = {
        "format": JOB_FORMAT, "format_version": FORMAT_VERSION, "schema_version": SCHEMA_VERSION,
        "app_version": __version__, "job_id": job_id, "project_id": project["id"], "project_name": project.get("name", ""),
        "language": project.get("language", "en"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "chapters": [{"chapter_id": c["chapter_id"], "title": c["title"], "order": c["order"],
                      "script_status": scripts.get(c["chapter_id"], {}).get("status", "missing")} for c in chapters],
        "contains_voice_samples": bool(voice_profile), "contains_credentials": False,
        "voice_profile": ({"id": voice_profile["id"], "name": voice_profile["name"], "language": voice_profile["language"],
                           "engine": voice_profile["engine"], "xtts_license_accepted": voice_profile.get("xtts_license_accepted", False)}
                          if voice_profile else None),
    }
    refs = {c["chapter_id"]: c.get("source_references", []) for c in chapters}
    doc_content = {"documents": [{"document": d.get("document"), "file_type": d.get("file_type"), "page_count": d.get("page_count"),
                                  "sha256": d.get("sha256"), "failed_pages": d.get("failed_pages", [])} for d in documents],
                   "chapters": [{"chapter_id": c["chapter_id"], "title": c["title"], "order": c["order"],
                                 "blocks": c.get("blocks", [])} for c in chapters]}
    Path(out_zip).parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("project_settings.json", json.dumps(settings, ensure_ascii=False, indent=2))
        z.writestr("document_content.json", json.dumps(doc_content, ensure_ascii=False))
        z.writestr("source_references.json", json.dumps(refs, ensure_ascii=False, indent=2))
        for cid, sc in scripts.items():
            z.writestr(f"chapter_scripts/{cid}.json", json.dumps(sc, ensure_ascii=False, indent=2))
        for cid, sc in (scenes or {}).items():
            z.writestr(f"scene_configuration/{cid}.json", json.dumps({"chapter_id": cid, "scenes": sc}, ensure_ascii=False))
        z.writestr("required_assets/README.txt", "Optional assets (fonts, images) authorised by the user.\n")
        if voice_profile:
            z.write(voice_profile["sample_path"], f"voice_profiles/{voice_profile['id']}/sample.wav")
            z.writestr(f"voice_profiles/{voice_profile['id']}/consent.json", json.dumps(voice_profile["consent"], ensure_ascii=False, indent=1))
        for arc, local in assets or []:
            arc = check_member_name(arc)
            if Path(arc).suffix.lower() not in JOB_ALLOWED_EXT:
                raise PackageError(f"Asset type not allowed: {arc}")
            z.write(local, f"required_assets/{arc}")
    os.replace(tmp, out_zip)
    return manifest


def load_job_package(zip_path: str, dest: str) -> dict:
    """Used by the notebooks: extract and validate a job package."""
    safe_extract(zip_path, dest, JOB_ALLOWED_EXT)
    man = _read(Path(dest) / "project_manifest.json")
    if man.get("format") != JOB_FORMAT:
        raise PackageError("project_manifest.json is not an EduAnimate job manifest")
    if man.get("format_version") != FORMAT_VERSION:
        raise PackageError(f"Unsupported job format version {man.get('format_version')}")
    for key in ("job_id", "project_id", "chapters"):
        if key not in man:
            raise PackageError(f"Manifest missing '{key}'")
    content = _read(Path(dest) / "document_content.json")
    settings = _read(Path(dest) / "project_settings.json")
    scripts = {}
    sdir = Path(dest) / "chapter_scripts"
    for f in sorted(sdir.glob("*.json")) if sdir.exists() else []:
        try:
            scripts[f.stem] = validate_script(_read(f))
        except ValueError as e:
            raise PackageError(f"Invalid script {f.name}: {e}") from e
    return {"manifest": man, "content": content, "settings": settings, "scripts": scripts, "dir": dest}


def _read(p: Path) -> dict:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise PackageError(f"Missing required file: {Path(p).name}") from e
    except json.JSONDecodeError as e:
        raise PackageError(f"Invalid JSON in {Path(p).name}: {e}") from e


# ------------------------------------------------------------------ results
def write_result_package(work_dir: str, out_zip: str, manifest: dict) -> str:
    """Zip `manifest`-referenced files from work_dir."""
    files = set()
    for ch in manifest.get("chapters", []):
        for k in ("script", "audio", "subtitles", "video", "scenes"):
            if ch.get(k):
                files.add(ch[k])
    for k in ("video", "subtitles"):
        if (manifest.get("final") or {}).get(k):
            files.add(manifest["final"][k])
    if manifest.get("log"):
        files.add(manifest["log"])
    tmp = out_zip + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("result_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for rel in sorted(files):
            p = Path(work_dir) / rel
            if p.exists():
                comp = zipfile.ZIP_STORED if p.suffix in (".mp4", ".wav") else zipfile.ZIP_DEFLATED
                z.write(p, rel, compress_type=comp)
    os.replace(tmp, out_zip)
    return out_zip


def validate_result_package(zip_path: str, staging_dir: str, project_id: str, known_chapter_ids: set[str]) -> dict:
    """Extract into staging_dir and validate everything. Returns {manifest, files, warnings}."""
    safe_extract(zip_path, staging_dir, RESULT_ALLOWED_EXT)
    root = Path(staging_dir)
    man = _read(root / "result_manifest.json")
    errors, warnings = [], []
    if man.get("format") != RESULT_FORMAT:
        raise PackageError("result_manifest.json is not an EduAnimate result manifest")
    if man.get("format_version") != FORMAT_VERSION:
        raise PackageError(f"Unsupported result format version {man.get('format_version')}")
    if man.get("project_id") != project_id:
        raise PackageError(f"This result belongs to project '{man.get('project_id')}', not to the selected project.")
    if not isinstance(man.get("chapters"), list):
        raise PackageError("Manifest has no chapter list")
    referenced = {"result_manifest.json"}
    for ch in man["chapters"]:
        cid = ch.get("chapter_id")
        if cid not in known_chapter_ids:
            errors.append(f"Unknown chapter id '{cid}'")
            continue
        for k, ext in (("script", ".json"), ("audio", ".wav"), ("subtitles", ".srt"), ("video", ".mp4"), ("scenes", ".json")):
            rel = ch.get(k)
            if not rel:
                if ch.get("status") == "completed" and k in ("video", "script"):
                    warnings.append(f"Chapter {cid}: no {k} included")
                continue
            rel = check_member_name(rel)
            referenced.add(rel)
            p = root / rel
            if not p.exists():
                errors.append(f"Chapter {cid}: missing file {rel}")
                continue
            if p.suffix.lower() != ext:
                errors.append(f"Chapter {cid}: {k} has wrong type ({p.suffix})")
                continue
            err = sniff_file(str(p))
            if err:
                errors.append(f"Chapter {cid}: {rel} is {err}")
            if k == "script" and not err:
                try:
                    sc = validate_script(json.loads(p.read_text(encoding="utf-8")))
                    if sc["chapter_id"] != cid or sc["project_id"] != project_id:
                        errors.append(f"Chapter {cid}: script IDs do not match")
                except ValueError as e:
                    errors.append(f"Chapter {cid}: {e}")
    final = man.get("final") or {}
    for k in ("video", "subtitles"):
        if final.get(k):
            rel = check_member_name(final[k])
            referenced.add(rel)
            p = root / rel
            if not p.exists():
                errors.append(f"Missing final {k}: {rel}")
            else:
                err = sniff_file(str(p))
                if err:
                    errors.append(f"Final {k} is {err}")
    if man.get("log"):
        referenced.add(check_member_name(man["log"]))
    extra = [str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file()]
    unexpected = [e for e in extra if e not in referenced]
    if unexpected:
        warnings.append(f"{len(unexpected)} unreferenced file(s) will be ignored: {', '.join(unexpected[:5])}")
    if errors:
        raise PackageError("Result package is invalid: " + "; ".join(errors[:10]))
    return {"manifest": man, "warnings": warnings}
