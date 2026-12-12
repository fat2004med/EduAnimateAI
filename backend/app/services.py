"""Business logic shared by the API routers, plus background job handlers."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import HTTPException

from eduanimate_core import tts as tts_mod
from eduanimate_core.pipeline import chapter_checkpoint, combine_lecture, narrate_chapter, render_chapter
from eduanimate_core.script_schema import script_duration, validate_script
from eduanimate_core.utils import atomic_write_json, read_json
from eduanimate_core.video import RenderError, estimate_size_mb, ffmpeg_status

from .config import DATA_DIR, load_settings
from .database import Chapter, Document, Job, Project, SessionLocal, jdump, jload, log_activity, now
from .jobs import JobContext, handler
from .storage import disk_free_gb, pipeline_dirs, project_paths, rel


# ------------------------------------------------------------------ lookups / serialisers
def get_project(db, pid: str) -> Project:
    p = db.get(Project, pid)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


def get_chapter(db, pid: str, cid: str) -> Chapter:
    c = db.get(Chapter, cid)
    if not c or c.project_id != pid:
        raise HTTPException(404, "Chapter not found")
    return c


def project_dict(db, p: Project) -> dict:
    chapters = db.query(Chapter).filter(Chapter.project_id == p.id).all()
    docs = db.query(Document).filter(Document.project_id == p.id).count()
    final = read_json(project_paths(p.id)["final"] / "lecture.json")
    return {
        "id": p.id, "name": p.name, "description": p.description, "language": p.language, "status": p.status,
        "settings": jload(p.settings, {}), "created_at": p.created_at, "updated_at": p.updated_at,
        "documents": docs, "chapters": len(chapters),
        "scripts_approved": sum(1 for c in chapters if c.script_status == "approved"),
        "chapters_rendered": sum(1 for c in chapters if c.render_status == "completed"),
        "duration": round(sum(c.duration for c in chapters), 1),
        "final_video": rel(final["video"]) if final and os.path.exists(final.get("video", "")) else None,
    }


def chapter_dict(c: Chapter, full: bool = False) -> dict:
    script = jload(c.script, None)
    d = {
        "id": c.id, "project_id": c.project_id, "order": c.order, "title": c.title, "word_count": c.word_count,
        "source_references": jload(c.source_refs, []), "script_status": c.script_status,
        "narration_status": c.narration_status, "render_status": c.render_status,
        "video": rel(c.video_path) if c.video_path and os.path.exists(c.video_path) else None,
        "subtitles": rel(c.subtitle_path) if c.subtitle_path and os.path.exists(c.subtitle_path) else None,
        "duration": c.duration, "origin": c.origin, "updated_at": c.updated_at,
        "estimated_duration": script_duration(script) if script else None,
        "sections": len(script["sections"]) if script else 0,
    }
    if full:
        d["blocks"] = jload(c.blocks, [])
        d["script"] = script
    return d


def touch(db, p: Project, status: str | None = None):
    p.updated_at = now()
    if status:
        p.status = status
    db.commit()
    write_project_snapshot(db, p)


def write_project_snapshot(db, p: Project) -> None:
    """Human-readable project.json on the data drive (used by backups and for recovery)."""
    chapters = db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all()
    docs = db.query(Document).filter(Document.project_id == p.id).all()
    atomic_write_json(project_paths(p.id)["project"] / "project.json", {
        "id": p.id, "name": p.name, "description": p.description, "language": p.language, "status": p.status,
        "settings": jload(p.settings, {}), "created_at": p.created_at, "updated_at": p.updated_at,
        "documents": [{"id": d.id, "filename": d.filename, "sha256": d.sha256, "stored_path": d.stored_path,
                       "extraction_path": d.extraction_path, "status": d.status} for d in docs],
        "chapters": [{"id": c.id, "order": c.order, "title": c.title, "script_status": c.script_status,
                      "render_status": c.render_status, "video": c.video_path} for c in chapters],
    })


def save_script(db, c: Chapter, script: dict, status: str | None = None) -> dict:
    s = load_settings()
    script["project_id"], script["chapter_id"] = c.project_id, c.id
    if status:
        script["status"] = status
    script = validate_script(script, wpm=s["speaking_wpm"])
    c.script = jdump(script)
    c.script_status = script["status"]
    c.updated_at = now()
    db.commit()
    atomic_write_json(project_paths(c.project_id)["scripts"] / f"{c.id}.json", script)
    return script


def project_settings(p: Project) -> dict:
    s = load_settings()
    video = {**s["video"], **(jload(p.settings, {}).get("video") or {})}
    voice = {**s["voice"], **(jload(p.settings, {}).get("voice") or {})}
    return {"video": video, "voice": voice, "language": p.language}


def render_estimate(db, p: Project, chapter_ids: list[str] | None = None, settings: dict | None = None) -> dict:
    chapters = db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all()
    if chapter_ids:
        chapters = [c for c in chapters if c.id in chapter_ids]
    vs = settings or project_settings(p)["video"]
    total = 0.0
    from eduanimate_core.pipeline import narration_summary
    for c in chapters:
        sc = jload(c.script, None)
        if sc:
            man = narration_summary(pipeline_dirs(p.id), c.id)
            spoken = sum((man.get(s_["section_id"]) or {}).get("duration") or s_.get("estimated_duration", 0) for s_ in sc["sections"])
            total += spoken + 3.5 + float(load_settings().get("section_pause", 0.7)) * len(sc["sections"])
    size = estimate_size_mb(total, vs.get("resolution", "720p"))
    need_gb = round((size * 2.2) / 1024 + 0.3, 2)  # final + scene cache + temp
    free = disk_free_gb(DATA_DIR)
    min_free = load_settings()["storage_min_free_gb"]
    ok = free - need_gb >= min_free
    return {"duration_s": round(total, 1), "duration_min": round(total / 60, 1), "estimated_size_mb": size,
            "space_needed_gb": need_gb, "free_gb": free, "min_free_gb": min_free, "ok": ok,
            "warning": None if ok else f"Rendering needs about {need_gb} GB and would leave less than {min_free} GB free "
                                       f"on the data drive. Free some space or use cloud rendering.",
            "render_time_hint_min": round(total / 60 / 5, 1)}


# ------------------------------------------------------------------ job handlers
def profile_dict(vp) -> dict:
    return {"id": vp.id, "name": vp.name, "language": vp.language, "speaker_name": vp.speaker_name,
            "consent_type": vp.consent_type, "consent_at": vp.consent_at, "sample_path": vp.sample_path,
            "quality": jload(vp.quality, {}), "engine": vp.engine, "xtts_license_accepted": bool(vp.xtts_license_accepted),
            "allow_cloud": bool(vp.allow_cloud), "created_at": vp.created_at, "updated_at": vp.updated_at,
            "model_dir": str(DATA_DIR / "Voices" / "models")}


def engine_context():
    from eduanimate_core.voice_engines import EngineContext
    from .database import VoiceProfile

    def lookup(pid: str):
        with SessionLocal() as db:
            vp = db.get(VoiceProfile, pid)
            return profile_dict(vp) if vp else None
    return EngineContext(str(DATA_DIR / "Voices"), load_settings().get("piper_exe") or None, lookup)


@handler("narration")
def job_narration(ctx: JobContext) -> dict:
    from eduanimate_core.pipeline import NarrationError
    from eduanimate_core.video import RenderCancelled
    prm = ctx.params
    with SessionLocal() as db:
        p = get_project(db, ctx.project_id)
        chapters = db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all()
        if prm.get("chapter_ids"):
            chapters = [c for c in chapters if c.id in prm["chapter_ids"]]
        items = [(c.id, c.title, jload(c.script, None), c.script_status) for c in chapters]
        language = p.language
    silent = bool(prm.get("silent_mode"))
    ectx = engine_context()
    done, failed = 0, []
    n = max(1, len(items))
    for i, (cid, title, script, status) in enumerate(items):
        if ctx.cancelled():
            raise RenderCancelled()
        if not script or status != "approved":
            failed.append(f"{title}: script not approved")
            continue
        _set_chapter(cid, narration_status="processing")
        try:
            narrate_chapter(script, pipeline_dirs(ctx.project_id), None if silent else prm.get("voice_id"), language,
                            speed=float(prm.get("speed", 1.0)), sentence_pause=float(prm.get("sentence_pause", 0.25)),
                            silent_mode=silent, engine_ctx=ectx,
                            acknowledged_approximation=bool(prm.get("acknowledge_approximation")),
                            force=bool(prm.get("force")), cancel=ctx.cancelled,
                            progress=lambda f, m, i=i: ctx.progress((i + f) / n, f"Chapter {i + 1}/{n}: {m}"))
            _set_chapter(cid, narration_status="silent" if silent else "completed", render_status="pending")
            ctx.log(f"{title}: {'silent track (Silent Video Mode)' if silent else 'narration generated with ' + str(prm.get('voice_id'))}")
            done += 1
        except RenderCancelled:
            _set_chapter(cid, narration_status="interrupted")
            raise
        except Exception as e:  # noqa: BLE001
            _set_chapter(cid, narration_status="failed")
            failed.append(f"{title}: {e}")
            ctx.log(f"{title}: FAILED — {e}")
    if failed:
        raise NarrationError(f"Narration completed for {done} chapter(s); failed for {len(failed)}: " + " | ".join(failed[:4]))
    return {"completed": done, "_message": f"Narration generated for {done} chapter(s)"}


@handler("kokoro_install")
def job_kokoro_install(ctx: JobContext) -> dict:
    from eduanimate_core.voice_engines import Kokoro
    Kokoro.install(DATA_DIR / "Voices", progress=lambda f, n: ctx.progress(f, f"Downloading {n}"))
    return {"_message": "Kokoro voices installed"}


def _set_chapter(cid: str, **kw):
    with SessionLocal() as db:
        c = db.get(Chapter, cid)
        if c:
            for k, v in kw.items():
                setattr(c, k, v)
            c.updated_at = now()
            db.commit()


@handler("render")
def job_render(ctx: JobContext) -> dict:
    prm = ctx.params
    ff = ffmpeg_status()
    if not ff["available"]:
        raise RenderError(ff["detail"])
    with SessionLocal() as db:
        p = get_project(db, ctx.project_id)
        settings = {**project_settings(p)["video"], **(prm.get("settings") or {})}
        settings["silent_mode"] = bool(prm.get("silent_mode", False))
        settings.setdefault("section_pause", float(load_settings().get("section_pause", 0.7)))
        all_ch = db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all()
        chapters = [c for c in all_ch if not prm.get("chapter_ids") or c.id in prm["chapter_ids"]]
        items = [(c.id, c.title, jload(c.script, None), c.script_status) for c in chapters]
        est = render_estimate(db, p, [c.id for c in chapters], settings)
        p.status = "processing"
        db.commit()
    if not est["ok"] and not prm.get("ignore_space_warning"):
        raise RenderError(est["warning"])
    n = max(1, len(items))
    results, failed = {}, []
    for i, (cid, title, script, status) in enumerate(items):
        if ctx.cancelled():
            from eduanimate_core.video import RenderCancelled
            raise RenderCancelled()
        if not script or status != "approved":
            failed.append(f"{title}: script not approved")
            continue
        rec = chapter_checkpoint(pipeline_dirs(ctx.project_id), script, settings)
        if rec and not prm.get("force"):
            ctx.log(f"{cid}: already rendered — reusing checkpoint")
            results[cid] = rec
            _set_chapter(cid, render_status="completed", video_path=rec["video"], subtitle_path=rec["subtitles"], duration=rec["duration"])
            continue
        _set_chapter(cid, render_status="processing")
        try:
            rec = render_chapter(script, pipeline_dirs(ctx.project_id), settings, cancel=ctx.cancelled,
                                 progress=lambda f, m, i=i: ctx.progress((i + f) / (n + 0.3), f"Chapter {i + 1}/{n}: {m}"),
                                 log=ctx.log)
            results[cid] = rec
            _set_chapter(cid, render_status="completed", video_path=rec["video"], subtitle_path=rec["subtitles"], duration=rec["duration"])
            ctx.log(f"{cid}: chapter video saved ({rec['duration']} s, audio: {rec['audio_engine']})")
        except Exception as e:  # noqa: BLE001
            from eduanimate_core.video import RenderCancelled
            if isinstance(e, RenderCancelled):
                _set_chapter(cid, render_status="interrupted")
                raise
            _set_chapter(cid, render_status="failed")
            failed.append(f"{title}: {e}")
            ctx.log(f"{cid}: FAILED {e}")
    final = None
    with SessionLocal() as db:
        p = db.get(Project, ctx.project_id)
        all_ch = db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all()
        all_done = all(c.render_status == "completed" and c.video_path and os.path.exists(c.video_path) for c in all_ch)
        recs = [read_json(Path(c.video_path).with_suffix(".json")) for c in all_ch] if all_done else []
    if prm.get("combine", True) and all_done and recs and all(recs):
        ctx.progress(0.95, "Combining chapters into the final lecture…")
        final = combine_lecture(recs, pipeline_dirs(ctx.project_id))
        ctx.log(f"Final lecture: {final['video']} ({final['duration']} s)")
    with SessionLocal() as db:
        p = db.get(Project, ctx.project_id)
        p.status = "completed" if final else ("failed" if failed else "draft")
        p.updated_at = now()
        db.commit()
        write_project_snapshot(db, p)
        log_activity(db, "render", f"Rendered {len(results)} chapter(s)" + (", final lecture created" if final else ""), p.id)
    if failed:
        raise RenderError(f"{len(results)} chapter(s) completed, {len(failed)} failed: " + "; ".join(failed))
    return {"chapters": list(results), "final": rel(final["video"]) if final else None,
            "_message": f"Rendered {len(results)} chapter(s)" + ("; final lecture ready" if final else "")}


@handler("voice_download")
def job_voice_download(ctx: JobContext) -> dict:
    res = tts_mod.download_voice(ctx.params["voice_id"], DATA_DIR / "Voices",
                                 progress=lambda f, name: ctx.progress(f, f"Downloading {name}"))
    return {**res, "_message": f"Voice {res['id']} installed"}


def jobs_for(db, pid: str | None = None, limit: int = 50) -> list[dict]:
    q = db.query(Job).filter(Job.status != "dismissed")
    if pid:
        q = q.filter(Job.project_id == pid)
    out = []
    for j in q.order_by(Job.created_at.desc()).limit(limit).all():
        out.append({"id": j.id, "project_id": j.project_id, "project_name": (db.get(Project, j.project_id).name if j.project_id and db.get(Project, j.project_id) else ""), "kind": j.kind, "status": j.status, "progress": j.progress,
                    "message": j.message, "params": jload(j.params, {}), "result": jload(j.result, {}), "error": j.error,
                    "log": j.log, "created_at": j.created_at, "updated_at": j.updated_at, "finished_at": j.finished_at})
    return out
