"""Health, dashboard, settings, storage, hardware checker and activity history."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException

from eduanimate_core import __version__
from eduanimate_core.content import LANGUAGES
from eduanimate_core.hardware import system_report

from ..config import DATA_DIR, DEFAULT_SETTINGS, load_settings, save_settings
from ..database import Activity, Chapter, Document, Job, Project
from ..jobs import manager
from ..storage import cleanup_temp, storage_report
from .projects import db_dep

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health():
    return {"status": "ok", "version": __version__, "data_dir": str(DATA_DIR)}


@router.get("/dashboard")
def dashboard(db=Depends(db_dep)):
    projects = db.query(Project).all()
    st = storage_report()
    s = load_settings()
    recent = db.query(Project).order_by(Project.updated_at.desc()).limit(5).all()
    from ..services import project_dict
    return {
        "total_projects": len(projects),
        "completed_lectures": sum(1 for p in projects if p.status == "completed"),
        "processing_lectures": db.query(Job).filter(Job.status.in_(["processing", "pending"])).count(),
        "saved_documents": db.query(Document).count(),
        "chapters": db.query(Chapter).count(),
        "storage": {"free_gb": st["disk"]["free_gb"], "total_gb": st["disk"]["total_gb"], "level": st["level"],
                    "app_total_mb": st["app_total_mb"]},
        "processing_mode": s["processing_mode"],
        "recent_projects": [project_dict(db, p) for p in recent],
        "interrupted_jobs": db.query(Job).filter(Job.status == "interrupted").count(),
    }


@router.get("/settings")
def get_settings():
    return {"settings": load_settings(), "defaults": DEFAULT_SETTINGS, "languages": LANGUAGES, "data_dir": str(DATA_DIR)}


@router.put("/settings")
def put_settings(body: dict):
    s = body.get("settings", body)
    if "max_upload_mb" in s and not (1 <= int(s["max_upload_mb"]) <= 500):
        raise HTTPException(400, "Upload limit must be between 1 and 500 MB")
    if "speaking_wpm" in s and not (80 <= int(s["speaking_wpm"]) <= 220):
        raise HTTPException(400, "Speaking rate must be between 80 and 220 words per minute")
    for k in ("ffmpeg_dir", "piper_exe", "export_dir", "custom_font_dir"):
        v = s.get(k)
        if v and not os.path.exists(v):
            raise HTTPException(400, f"Path does not exist: {v}")
    if s.get("export_dir"):
        os.makedirs(s["export_dir"], exist_ok=True)
    return {"settings": save_settings(s)}


@router.get("/system/check")
def system_check():
    extra = ["C:\\"] if os.name == "nt" else []
    return system_report(str(DATA_DIR), extra)


@router.get("/system/storage")
def storage():
    return storage_report()


@router.post("/system/cleanup-temp")
def cleanup():
    if manager.active_count():
        raise HTTPException(409, "A job is running; clean up after it finishes.")
    return cleanup_temp(0)


@router.get("/activity")
def activity(project_id: str | None = None, limit: int = 100, db=Depends(db_dep)):
    q = db.query(Activity)
    if project_id:
        q = q.filter(Activity.project_id == project_id)
    names = {p.id: p.name for p in db.query(Project).all()}
    return [{"id": a.id, "project_id": a.project_id, "project_name": names.get(a.project_id or "", ""), "kind": a.kind,
             "message": a.message, "created_at": a.created_at} for a in q.order_by(Activity.id.desc()).limit(min(limit, 500)).all()]
