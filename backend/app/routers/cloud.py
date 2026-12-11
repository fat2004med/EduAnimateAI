"""Cloud job export (ZIP for Colab/Kaggle) and result import."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from eduanimate_core.packaging import PackageError, create_job_package, validate_result_package
from eduanimate_core.pipeline import narration_summary
from eduanimate_core.utils import atomic_write_json, read_json, safe_filename

from ..config import DATA_DIR, export_dir
from ..database import Chapter, Document, jload, log_activity, now
from ..services import get_project, project_settings, save_script, write_project_snapshot
from ..storage import project_paths, rel
from .projects import db_dep

router = APIRouter(prefix="/api", tags=["cloud"])


class ExportIn(BaseModel):
    confirm_upload_privacy: bool = False
    chapter_ids: list[str] | None = None
    include_fonts: bool = False
    narration_voice: str | None = None        # e.g. "mms", "kokoro:af_heart", "profile:<id>", "silent"
    speed: float = 1.0
    include_voice_profile: str | None = None  # profile id — sample is only included with explicit confirmation
    confirm_voice_upload: bool = False


@router.post("/projects/{pid}/cloud/export")
def export_job(pid: str, body: ExportIn, db=Depends(db_dep)):
    p = get_project(db, pid)
    if not body.confirm_upload_privacy:
        raise HTTPException(400, "Please confirm that you are allowed to upload this material to Google Colab/Kaggle.")
    chs = db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()
    if body.chapter_ids:
        chs = [c for c in chs if c.id in body.chapter_ids]
    if not chs:
        raise HTTPException(400, "Detect chapters before exporting")
    docs = [read_json(d.extraction_path, {}) for d in db.query(Document).filter(Document.project_id == pid).all()]
    chapters = [{"chapter_id": c.id, "title": c.title, "order": c.order, "blocks": jload(c.blocks, []),
                 "source_references": jload(c.source_refs, [])} for c in chs]
    scripts = {c.id: jload(c.script, None) for c in chs if c.script}
    scenes = {}
    for c in chs:
        s = read_json(project_paths(pid)["scenes"] / f"{c.id}.json")
        if s:
            scenes[c.id] = s.get("scenes", [])
    settings = project_settings(p)
    settings.pop("voice", None)  # no local voice paths / personal data in the package
    assets = []
    if body.include_fonts:
        from eduanimate_core.fonts import font_status
        for k, path in font_status().items():
            if isinstance(path, str) and os.path.exists(path):
                assets.append((f"fonts/{Path(path).name}", path))
    vprof = None
    if body.include_voice_profile:
        from ..database import VoiceProfile
        from ..services import profile_dict
        vp = db.get(VoiceProfile, body.include_voice_profile)
        if not vp:
            raise HTTPException(404, "Voice profile not found")
        if not vp.allow_cloud:
            raise HTTPException(400, "This voice profile does not allow cloud processing. Enable 'Allow cloud processing' "
                                     "for the profile in Voice Studio first.")
        if not body.confirm_voice_upload:
            raise HTTPException(400, f"Confirm that the voice sample of '{vp.speaker_name}' may be uploaded to Colab/Kaggle.")
        vprof = profile_dict(vp)
        vprof["consent"] = json.loads((DATA_DIR / "Voices" / "profiles" / vp.id / "consent.json").read_text(encoding="utf-8"))
    nv = body.narration_voice or ("profile:" + body.include_voice_profile if body.include_voice_profile else "auto")
    if nv.startswith("profile:") and (not vprof or nv.split(":", 1)[1] != vprof["id"]):
        raise HTTPException(400, "To narrate with a personal voice in the cloud, include that voice profile in the package.")
    settings["narration"] = {"voice": nv, "speed": body.speed, "language": p.language}
    out = export_dir() / f"{safe_filename(p.name)}_{pid}_{time.strftime('%Y%m%d_%H%M%S')}_job.zip"
    man = create_job_package(str(out), {"id": p.id, "name": p.name, "language": p.language, "description": p.description},
                             settings, docs, chapters, scripts, scenes, assets, voice_profile=vprof)
    if vprof:
        from ..routers.voice import _log_consent
        _log_consent({"event": "sample_exported_for_cloud", "profile_id": vprof["id"], "job_id": man["job_id"], "timestamp": now()})
    log_activity(db, "cloud_export", f"Exported cloud job {man['job_id']} ({out.stat().st_size / 1e6:.1f} MB)", pid)
    return {"job_id": man["job_id"], "path": rel(out) if str(out).startswith(str(DATA_DIR)) else str(out),
            "absolute_path": str(out), "size_mb": round(out.stat().st_size / 1e6, 2), "manifest": man}


@router.get("/projects/{pid}/cloud/exports")
def list_exports(pid: str, db=Depends(db_dep)):
    get_project(db, pid)
    out = []
    for f in sorted(export_dir().glob(f"*_{pid}_*_job.zip"), reverse=True):
        out.append({"name": f.name, "path": rel(f), "absolute_path": str(f), "size_mb": round(f.stat().st_size / 1e6, 2)})
    for d in sorted((project_paths(pid)["imports"]).glob("*")) if project_paths(pid)["imports"].exists() else []:
        man = read_json(d / "result_manifest.json")
        if man:
            out.append({"import": d.name, "job_id": man.get("job_id"), "created_at": man.get("created_at"),
                        "generator": man.get("generator", {}).get("llm")})
    return out


@router.post("/projects/{pid}/cloud/import")
async def import_result(pid: str, file: UploadFile = File(...), overwrite: bool = Form(False),
                        import_scripts: bool = Form(True), db=Depends(db_dep)):
    p = get_project(db, pid)
    chs = {c.id: c for c in db.query(Chapter).filter(Chapter.project_id == pid).all()}
    tmpdir = Path(tempfile.mkdtemp(dir=str(DATA_DIR / "Temp"), prefix="import_"))
    zpath = tmpdir / "result.zip"
    try:
        with open(zpath, "wb") as f:
            while chunk := await file.read(1 << 20):
                f.write(chunk)
        staging = tmpdir / "staging"
        try:
            res = validate_result_package(str(zpath), str(staging), pid, set(chs))
        except PackageError as e:
            raise HTTPException(422, str(e)) from e
        man = res["manifest"]
        dest_root = project_paths(pid)["imports"] / safe_filename(man["job_id"])
        conflicts = []
        pp = project_paths(pid)
        for ch in man["chapters"]:
            c = chs[ch["chapter_id"]]
            if ch.get("video") and c.video_path and os.path.exists(c.video_path):
                conflicts.append(f"{c.title}: chapter video")
            if import_scripts and ch.get("script") and c.script_status == "approved":
                conflicts.append(f"{c.title}: approved script")
        if dest_root.exists():
            conflicts.append("this result package was already imported")
        if (man.get("final") or {}).get("video") and (pp["final"] / "lecture.mp4").exists():
            conflicts.append("final lecture video")
        if conflicts and not overwrite:
            return {"status": "confirm_overwrite", "conflicts": conflicts, "warnings": res["warnings"],
                    "message": "Some existing files would be replaced. Re-import with 'overwrite' to confirm."}
        # keep an untouched copy of the result package files (the original project files stay safe)
        if dest_root.exists():
            shutil.rmtree(dest_root)
        shutil.copytree(staging, dest_root)
        imported = []
        for ch in man["chapters"]:
            c = chs[ch["chapter_id"]]
            if import_scripts and ch.get("script"):
                sc = read_json(dest_root / ch["script"])
                # scripts generated in the cloud come back as drafts for review; locally approved ones stay approved
                save_script(db, c, sc, status="approved" if sc.get("status") == "approved" else "draft")
            if ch.get("video") and ch.get("status") == "completed":
                pp["videos"].mkdir(parents=True, exist_ok=True)
                pp["subtitles"].mkdir(parents=True, exist_ok=True)
                v = pp["videos"] / f"{c.id}.mp4"
                if v.exists():
                    v.replace(pp["videos"] / f"{c.id}.previous.mp4")  # previous version kept until next import
                shutil.copy2(dest_root / ch["video"], v)
                srt = None
                if ch.get("subtitles"):
                    srt = pp["subtitles"] / f"{c.id}.srt"
                    shutil.copy2(dest_root / ch["subtitles"], srt)
                from eduanimate_core.video import probe
                info = probe(v)
                atomic_write_json(pp["videos"] / f"{c.id}.json", {"chapter_id": c.id, "video": str(v), "subtitles": str(srt) if srt else "",
                                                                    "duration": round(info["duration"], 2), "size_bytes": info["size"],
                                                                    "origin": "cloud", "job_id": man["job_id"]})
                c.video_path, c.subtitle_path = str(v), str(srt) if srt else ""
                c.duration, c.render_status, c.origin = round(info["duration"], 2), "completed", "cloud"
            if ch.get("audio"):
                c.narration_status = "completed"
            c.updated_at = now()
            imported.append(c.title)
        db.commit()
        final_rel = (man.get("final") or {}).get("video")
        if final_rel:
            pp["final"].mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest_root / final_rel, pp["final"] / "lecture.mp4")
            if (man.get("final") or {}).get("subtitles"):
                shutil.copy2(dest_root / man["final"]["subtitles"], pp["final"] / "lecture.srt")
            from eduanimate_core.video import probe
            info = probe(pp["final"] / "lecture.mp4")
            atomic_write_json(pp["final"] / "lecture.json", {"video": str(pp["final"] / "lecture.mp4"),
                                                             "subtitles": str(pp["final"] / "lecture.srt"),
                                                             "duration": round(info["duration"], 2), "size_bytes": info["size"],
                                                             "origin": "cloud"})
            p.status = "completed"
        write_project_snapshot(db, p)
        log_activity(db, "cloud_import", f"Imported cloud result {man['job_id']} ({len(imported)} chapter(s))", pid)
        return {"status": "imported", "job_id": man["job_id"], "chapters": imported, "final": bool(final_rel),
                "warnings": res["warnings"], "stored_in": rel(dest_root)}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
