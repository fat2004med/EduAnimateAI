"""Voice studio, narration, animation studio, rendering, jobs, video library and file serving."""
from __future__ import annotations

import io
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from eduanimate_core import tts as tts_mod
from eduanimate_core.pipeline import narration_problems, narration_summary
from eduanimate_core.rasterizer import render_still
from eduanimate_core.scenes import TEMPLATE_INFO, THEMES, build_chapter_scenes
from eduanimate_core.svg_export import scene_to_svg
from eduanimate_core.utils import read_json, safe_filename
from eduanimate_core.video import RESOLUTIONS

from ..config import DATA_DIR, export_dir, load_settings
from ..database import Chapter, Document, Job, Project, jload, log_activity
from ..jobs import manager
from ..services import chapter_dict, get_chapter, get_project, jobs_for, project_settings, render_estimate
from ..storage import pipeline_dirs, project_paths, rel, safe_data_path
from .projects import db_dep

router = APIRouter(prefix="/api", tags=["media"])


# ------------------------------------------------------------------ animation studio
@router.get("/animation/templates")
def templates():
    return {"templates": [{"id": k, "category": v[0], "description": v[1]} for k, v in TEMPLATE_INFO.items()],
            "themes": list(THEMES)}


def _scenes_for(pid: str, c: Chapter, aspect: str, theme: str) -> list[dict]:
    sc = jload(c.script, None)
    if not sc:
        raise HTTPException(400, "Generate a script for this chapter first")
    man = narration_summary(pipeline_dirs(pid), c.id)
    durations = {k: v["duration"] + float(load_settings().get("section_pause", 0.7)) for k, v in man.items()}
    cues = {k: v.get("segments") or [] for k, v in man.items()}
    return build_chapter_scenes(sc, durations, aspect, theme, cues=cues)


@router.get("/projects/{pid}/chapters/{cid}/scenes")
def scenes(pid: str, cid: str, aspect: Optional[str] = None, theme: Optional[str] = None, db=Depends(db_dep)):
    p = get_project(db, pid)
    c = get_chapter(db, pid, cid)
    vs = project_settings(p)["video"]
    sc = _scenes_for(pid, c, aspect or vs["aspect"], theme or vs["theme"])
    return [{k: v for k, v in s.items() if k != "shapes"} | {"shape_count": len(s["shapes"])} for s in sc]


@router.get("/projects/{pid}/chapters/{cid}/scenes/{index}/svg")
def scene_svg(pid: str, cid: str, index: int, aspect: Optional[str] = None, theme: Optional[str] = None, db=Depends(db_dep)):
    p = get_project(db, pid)
    c = get_chapter(db, pid, cid)
    vs = project_settings(p)["video"]
    sc = _scenes_for(pid, c, aspect or vs["aspect"], theme or vs["theme"])
    if not 0 <= index < len(sc):
        raise HTTPException(404, "Scene not found")
    return Response(scene_to_svg(sc[index]), media_type="image/svg+xml")


@router.get("/projects/{pid}/chapters/{cid}/scenes/{index}/still.png")
def scene_still(pid: str, cid: str, index: int, t: Optional[float] = None, aspect: Optional[str] = None,
                theme: Optional[str] = None, db=Depends(db_dep)):
    p = get_project(db, pid)
    c = get_chapter(db, pid, cid)
    vs = project_settings(p)["video"]
    sc = _scenes_for(pid, c, aspect or vs["aspect"], theme or vs["theme"])
    if not 0 <= index < len(sc):
        raise HTTPException(404, "Scene not found")
    s = sc[index]
    w, h = (960, 540) if s["width"] > s["height"] else (540, 960)
    img = render_still(s, s["duration"] - 0.05 if t is None else t, w, h, supersample=1)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


class SectionVisual(BaseModel):
    section_id: str
    template: str
    params: Optional[dict] = None


@router.post("/projects/{pid}/chapters/{cid}/scenes/visual")
def set_visual(pid: str, cid: str, body: SectionVisual, db=Depends(db_dep)):
    from ..services import save_script
    c = get_chapter(db, pid, cid)
    sc = jload(c.script, None)
    if not sc:
        raise HTTPException(400, "No script")
    if body.template not in TEMPLATE_INFO:
        raise HTTPException(400, "Unknown template")
    for s in sc["sections"]:
        if s["section_id"] == body.section_id:
            s["animation_instructions"] = {"template": body.template, "params": {**s["animation_instructions"].get("params", {}), **(body.params or {})}}
            break
    else:
        raise HTTPException(404, "Section not found")
    status = sc.get("status", "draft")
    return save_script(db, c, sc, status=status)


# ------------------------------------------------------------------ rendering
class RenderIn(BaseModel):
    chapter_ids: Optional[list[str]] = None
    silent_mode: bool = False  # explicit "Silent Video Mode" — never chosen automatically
    settings: Optional[dict] = None
    combine: bool = True
    force: bool = False
    ignore_space_warning: bool = False


@router.post("/projects/{pid}/render/estimate")
def estimate(pid: str, body: RenderIn, db=Depends(db_dep)):
    p = get_project(db, pid)
    vs = {**project_settings(p)["video"], **(body.settings or {})}
    return render_estimate(db, p, body.chapter_ids, vs)


@router.post("/projects/{pid}/render")
def start_render(pid: str, body: RenderIn, db=Depends(db_dep)):
    p = get_project(db, pid)
    vs = {**project_settings(p)["video"], **(body.settings or {})}
    if (vs.get("resolution"), vs.get("aspect")) not in RESOLUTIONS:
        raise HTTPException(400, "Unsupported resolution/aspect")
    if int(vs.get("fps", 25)) not in (24, 25, 30):
        raise HTTPException(400, "FPS must be 24, 25 or 30")
    chs = db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()
    target = [c for c in chs if not body.chapter_ids or c.id in body.chapter_ids]
    if not target:
        raise HTTPException(400, "No chapters to render")
    na = [c.title for c in target if c.script_status != "approved"]
    if na:
        raise HTTPException(400, "Approve these scripts first: " + ", ".join(na[:5]))
    vs["silent_mode"] = bool(body.silent_mode)
    missing = []
    for c in target:
        sc = jload(c.script, None)
        probs = narration_problems(sc, pipeline_dirs(pid), body.silent_mode) if sc else ["no script"]
        if probs:
            missing.append(f"{c.title}: {probs[0]}" + (f" (+{len(probs) - 1} more)" if len(probs) > 1 else ""))
    if missing:
        hint = ("Generate narration in Voice Studio first." if not body.silent_mode else
                "Even Silent Video Mode needs the silent tracks generated in Voice Studio (choose 'Silent Video Mode' there).")
        raise HTTPException(400, "Narration is missing — " + "; ".join(missing[:4]) + ". " + hint)
    est = render_estimate(db, p, [c.id for c in target], vs)
    if not est["ok"] and not body.ignore_space_warning:
        raise HTTPException(409, est["warning"])
    params = body.model_dump()
    params["settings"] = vs
    jid = manager.submit("render", pid, params, "Render queued")
    log_activity(db, "render_started", f"Render started for {len(target)} chapter(s)", pid)
    return {"job_id": jid, "estimate": est}


@router.get("/jobs")
def list_jobs(project_id: Optional[str] = None, db=Depends(db_dep)):
    return jobs_for(db, project_id)


@router.get("/jobs/{jid}")
def get_job(jid: str, db=Depends(db_dep)):
    j = [x for x in jobs_for(db, None, 500) if x["id"] == jid]
    if not j:
        raise HTTPException(404, "Job not found")
    return j[0]


@router.post("/jobs/{jid}/cancel")
def cancel_job(jid: str):
    if not manager.cancel(jid):
        raise HTTPException(404, "Job not found")
    return {"cancelling": jid}


@router.post("/jobs/{jid}/resume")
def resume_job(jid: str, db=Depends(db_dep)):
    j = db.get(Job, jid)
    if not j:
        raise HTTPException(404, "Job not found")
    if j.status not in ("failed", "interrupted", "cancelled"):
        raise HTTPException(400, f"Job is {j.status}; only failed, interrupted or cancelled jobs can be resumed")
    manager.resume(jid)
    return {"resumed": jid}


@router.post("/jobs/{jid}/dismiss")
def dismiss_job(jid: str):
    if not manager.dismiss(jid):
        raise HTTPException(400, "Only finished, failed, cancelled or interrupted jobs can be dismissed")
    return {"dismissed": jid}


@router.post("/projects/{pid}/chapters/{cid}/reset-render")
def reset_render(pid: str, cid: str, clear_cache: bool = False, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    pp = project_paths(pid)
    for f in (pp["videos"] / f"{cid}.json",):
        f.unlink(missing_ok=True)
    if clear_cache:
        shutil.rmtree(pp["render_cache"] / cid, ignore_errors=True)
    c.render_status = "pending"
    db.commit()
    return chapter_dict(c)


# ------------------------------------------------------------------ video library & files
@router.get("/videos")
def video_library(db=Depends(db_dep)):
    out = []
    for p in db.query(Project).order_by(Project.updated_at.desc()).all():
        pp = project_paths(p.id)
        final = read_json(pp["final"] / "lecture.json")
        chapters = []
        for c in db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all():
            if c.video_path and os.path.exists(c.video_path):
                chapters.append({"chapter_id": c.id, "title": c.title, "video": rel(c.video_path),
                                 "subtitles": rel(c.subtitle_path) if c.subtitle_path else None, "duration": c.duration,
                                 "size_mb": round(os.path.getsize(c.video_path) / 1e6, 1), "origin": c.origin})
        if final and os.path.exists(final["video"]):
            final = {"video": rel(final["video"]), "subtitles": rel(final["subtitles"]), "duration": final["duration"],
                     "size_mb": round(os.path.getsize(final["video"]) / 1e6, 1)}
        else:
            final = None
        if chapters or final:
            out.append({"project_id": p.id, "project_name": p.name, "final": final, "chapters": chapters})
    return out


@router.get("/files")
def serve_file(path: str, download: bool = False):
    f = safe_data_path(path)
    if (DATA_DIR / "Voices" / "profiles").resolve() in f.parents:
        raise HTTPException(403, "Voice samples are only available through the Voice Studio")
    media = {".mp4": "video/mp4", ".wav": "audio/wav", ".srt": "text/plain; charset=utf-8", ".json": "application/json",
             ".zip": "application/zip", ".webm": "video/webm",
             ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".png": "image/png", ".svg": "image/svg+xml"}.get(f.suffix.lower(), "application/octet-stream")
    return FileResponse(str(f), media_type=media, filename=f.name if download else None)


@router.get("/files/vtt")
def serve_vtt(path: str):
    """Convert an SRT file to WebVTT for the browser's <track> element."""
    f = safe_data_path(path)
    if f.suffix.lower() != ".srt":
        raise HTTPException(400, "Not an SRT file")
    body = f.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    import re as _re
    body = _re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", body)
    return Response("WEBVTT\n\n" + body, media_type="text/vtt; charset=utf-8")


class CopyOut(BaseModel):
    path: str


@router.post("/files/copy-to-output")
def copy_to_output(body: CopyOut):
    f = safe_data_path(body.path)
    dest = export_dir() / f.name
    if dest.exists():
        dest = dest.with_name(f"{dest.stem}_{int(time.time())}{dest.suffix}")
    shutil.copy2(f, dest)
    return {"copied_to": str(dest)}
