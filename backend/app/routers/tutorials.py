"""Tutorial Voiceover Studio API: screen recording + timestamped script + (cloned) voice -> narrated MP4.

Folder per tutorial (on the data drive):  Tutorials/<id>/
    source.<ext>        the screen recording (never sent to the cloud)
    tutorial.json       name, lines, voice settings
    audio/<key>.wav     generated line audio (+ .json with sentence timings)
    work/               cut/frozen parts (cache), narration track
    output/tutorial.mp4 + tutorial.srt
    render.json         last render record
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from eduanimate_core import voiceover as vo
from eduanimate_core.utils import atomic_write_json, new_id, read_json, safe_filename

from ..config import DATA_DIR, export_dir, load_settings
from ..database import SessionLocal, VoiceProfile, log_activity, now
from ..jobs import JobContext, handler, manager
from ..storage import disk_free_gb, rel
from .projects import db_dep

router = APIRouter(prefix="/api", tags=["tutorials"])
ROOT = DATA_DIR / "Tutorials"
MAX_VIDEO_GB = 6


def tdir(tid: str) -> Path:
    if not tid.startswith("tut_") or not tid.replace("_", "").isalnum():
        raise HTTPException(400, "Invalid tutorial id")
    return ROOT / tid


def load(tid: str) -> dict:
    t = read_json(tdir(tid) / "tutorial.json", None)
    if not t:
        raise HTTPException(404, "Tutorial not found")
    return t


def save(t: dict) -> None:
    t["updated_at"] = now()
    atomic_write_json(tdir(t["id"]) / "tutorial.json", t)


def durations(t: dict) -> tuple[dict[str, float], dict[str, dict]]:
    adir = tdir(t["id"]) / "audio"
    metas = {}
    for ln in t["lines"]:
        m = vo.line_audio(adir, vo.line_key(ln["text"], t["voice_id"] or "", t["speed"]))
        if m:
            metas[ln["id"]] = m
    return {k: m["duration"] for k, m in metas.items()}, metas


def plan_for(t: dict) -> dict:
    d, _ = durations(t)
    card = float(t["disclosure"]["seconds"]) if t["disclosure"].get("enabled") else 0.0
    return vo.plan_timeline(t["lines"], d, t["video"]["duration"], fps=t.get("fps", 30), card_seconds=card,
                            keep_sound=t.get("keep_sound") or [])


def view(t: dict) -> dict:
    out = {**t}
    try:
        out["plan"] = plan_for(t)
        out["plan"].pop("pieces", None)
        out["plan_error"] = None
    except vo.VoiceoverError as e:
        out["plan"], out["plan_error"] = None, str(e)
    out["video_url_path"] = rel(tdir(t["id"]) / t["video"]["file"])
    rec = read_json(tdir(t["id"]) / "render.json", None)
    if rec and os.path.exists(rec.get("video", "")):
        out["result"] = {**rec, "video": rel(rec["video"]), "subtitles": rel(rec["subtitles"]),
                         "stale": rec.get("signature") != signature(t)}
    else:
        out["result"] = None
    out["script_text"] = vo.script_to_text(t["lines"], t.get("keep_sound"))
    return out


def signature(t: dict) -> str:
    import hashlib
    return hashlib.sha1(json.dumps([t["lines"], t["voice_id"], t["speed"], t["disclosure"], t["resolution"], t.get("keep_sound") or []],
                                   sort_keys=True).encode()).hexdigest()[:16]


def check_voice(voice_id: str | None) -> None:
    """Tutorial scripts are English; refuse voices that cannot speak English (no silent substitution)."""
    from eduanimate_core import voice_engines as ve
    from eduanimate_core.languages import check_voice_language
    from ..services import engine_context
    if not voice_id:
        raise HTTPException(400, "Choose a voice first")
    try:
        fam = ve.voice_family(voice_id, engine_context())
    except ve.EngineError as e:
        raise HTTPException(400, str(e)) from e
    ok, msg = check_voice_language(fam, "en", False)
    if not ok:
        raise HTTPException(400, msg)


# ------------------------------------------------------------------ CRUD
@router.get("/tutorials")
def list_tutorials():
    out = []
    if ROOT.exists():
        for d in sorted(ROOT.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            t = read_json(d / "tutorial.json", None)
            if t:
                rec = read_json(d / "render.json", None)
                out.append({"id": t["id"], "name": t["name"], "lines": len(t["lines"]), "duration": t["video"]["duration"],
                            "created_at": t["created_at"], "updated_at": t.get("updated_at"),
                            "video": rel(rec["video"]) if rec and os.path.exists(rec.get("video", "")) else None})
    return out


@router.post("/tutorials")
async def create_tutorial(file: UploadFile = File(...), name: str = Form("")):
    from eduanimate_core.video import RenderError, probe
    ext = Path(file.filename or "").suffix.lower()
    if ext not in vo.VIDEO_EXT:
        raise HTTPException(400, f"Unsupported video type '{ext}'. Use MP4 (Windows Game Bar / OBS), MKV, WEBM or MOV.")
    min_free = load_settings().get("storage_min_free_gb", 5)
    if 0 <= disk_free_gb() < min_free + 1:
        raise HTTPException(507, f"Less than {min_free + 1} GB free on the data drive; free some space first.")
    tid = new_id("tut_")
    d = tdir(tid)
    d.mkdir(parents=True)
    dst = d / f"source{ext}"
    size = 0
    try:
        with open(dst, "wb") as f:
            while chunk := await file.read(4 << 20):
                size += len(chunk)
                if size > MAX_VIDEO_GB * 1024 ** 3:
                    raise HTTPException(413, f"Recording is larger than {MAX_VIDEO_GB} GB")
                f.write(chunk)
        try:
            info = probe(dst)  # read by FFprobe only; never executed
        except RenderError as e:
            raise HTTPException(422, f"This file could not be read as a video: {e}") from e
        if not info["video"] or info["duration"] <= 0.5:
            raise HTTPException(422, "This file has no video picture (or is shorter than half a second).")
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    s = load_settings()
    t = {"id": tid, "name": (name or Path(file.filename or "Tutorial").stem).strip()[:120], "created_at": now(),
         "video": {"file": dst.name, "original_name": (file.filename or "")[:200], "duration": round(info["duration"], 3),
                   "width": int(info["video"]["width"]), "height": int(info["video"]["height"]),
                   "size_mb": round(size / 1e6, 1), "had_audio": bool(info["audio"])},
         "lines": [], "keep_sound": [], "voice_id": (s.get("voice") or {}).get("voice_id"), "speed": 1.0, "fps": 30, "resolution": "1080p",
         "disclosure": {"enabled": True, "text": vo.DEFAULT_DISCLOSURE, "subtitle": "", "seconds": 4.0}}
    save(t)
    with SessionLocal() as db:
        log_activity(db, "tutorial", f"Tutorial '{t['name']}' created from a {t['video']['size_mb']} MB recording")
    return view(t)


@router.get("/tutorials/{tid}")
def get_tutorial(tid: str):
    return view(load(tid))


class Disclosure(BaseModel):
    enabled: bool = True
    text: str = vo.DEFAULT_DISCLOSURE
    subtitle: str = ""
    seconds: float = 4.0


class TutorialPatch(BaseModel):
    name: Optional[str] = None
    lines: Optional[list[dict]] = None
    script_text: Optional[str] = None
    voice_id: Optional[str] = None
    speed: Optional[float] = None
    resolution: Optional[str] = None
    disclosure: Optional[Disclosure] = None
    keep_sound: Optional[list[dict]] = None


@router.put("/tutorials/{tid}")
def update_tutorial(tid: str, body: TutorialPatch):
    t = load(tid)
    try:
        if body.script_text is not None:
            parsed = vo.parse_script(body.script_text)
            t["lines"] = parsed["lines"]
            t["keep_sound"] = vo.normalise_keep(parsed["keep_sound"], t["video"]["duration"])
        elif body.lines is not None:
            t["lines"] = vo.normalise_lines(body.lines)
        if body.keep_sound is not None:
            t["keep_sound"] = vo.normalise_keep(body.keep_sound, t["video"]["duration"])
    except vo.VoiceoverError as e:
        raise HTTPException(400, str(e)) from e
    if body.name:
        t["name"] = body.name.strip()[:120]
    if body.voice_id is not None:
        t["voice_id"] = body.voice_id or None
    if body.speed is not None:
        t["speed"] = round(min(1.5, max(0.7, body.speed)), 2)
    if body.resolution:
        if body.resolution not in ("720p", "1080p", "source"):
            raise HTTPException(400, "resolution must be 720p, 1080p or source")
        t["resolution"] = body.resolution
    if body.disclosure:
        dsc = body.disclosure.model_dump()
        dsc["text"] = (dsc["text"] or vo.DEFAULT_DISCLOSURE).strip()[:300]
        dsc["subtitle"] = dsc["subtitle"].strip()[:120]
        dsc["seconds"] = round(min(10.0, max(2.0, dsc["seconds"])), 1)
        t["disclosure"] = dsc
    save(t)
    return view(t)


@router.post("/tutorials/parse")
def parse_text(body: dict):
    try:
        return vo.parse_script(str(body.get("text", "")))
    except vo.VoiceoverError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/tutorials/{tid}")
def delete_tutorial(tid: str, confirm: bool = False):
    load(tid)
    if not confirm:
        raise HTTPException(400, "Deleting removes the recording, the generated voice and the finished video. Confirm to continue.")
    shutil.rmtree(tdir(tid), ignore_errors=True)
    return {"deleted": tid}


@router.get("/tutorials/{tid}/lines/{lid}/audio")
def line_audio(tid: str, lid: str):
    t = load(tid)
    _, metas = durations(t)
    if lid not in metas:
        raise HTTPException(404, "No audio for this line yet")
    return FileResponse(metas[lid]["path"], media_type="audio/wav")


# ------------------------------------------------------------------ jobs
class NarrateIn(BaseModel):
    line_ids: Optional[list[str]] = None
    force: bool = False


@router.post("/tutorials/{tid}/narrate")
def narrate(tid: str, body: NarrateIn):
    t = load(tid)
    if not t["lines"]:
        raise HTTPException(400, "Write at least one script line first")
    check_voice(t["voice_id"])
    jid = manager.submit("tutorial_voice", None, {"tutorial_id": tid, "line_ids": body.line_ids, "force": body.force},
                         f"Voice for tutorial '{t['name']}'")
    return {"job_id": jid}


@router.post("/tutorials/{tid}/render")
def render(tid: str):
    t = load(tid)
    try:
        plan = plan_for(t)
    except vo.VoiceoverError as e:
        raise HTTPException(400, str(e)) from e
    missing = [ln for ln in plan["lines"] if not ln["has_audio"]]
    if not plan["lines"]:
        raise HTTPException(400, "Write at least one script line first")
    if missing:
        raise HTTPException(400, f"{len(missing)} line(s) have no voice yet. Click 'Generate voice' first "
                                 "(or import the Colab result).")
    need_gb = (t["video"]["size_mb"] * 2 + plan["total"] * 0.6) / 1000
    min_free = load_settings().get("storage_min_free_gb", 5)
    if 0 <= disk_free_gb() < min_free + need_gb:
        raise HTTPException(507, f"Rendering needs about {need_gb:.1f} GB and would leave less than {min_free} GB free.")
    jid = manager.submit("tutorial_render", None, {"tutorial_id": tid}, f"Render tutorial '{t['name']}'")
    return {"job_id": jid}


@handler("tutorial_voice")
def job_tutorial_voice(ctx: JobContext) -> dict:
    from eduanimate_core import voice_engines as ve
    from eduanimate_core.pipeline import is_cloned_voice
    from ..services import engine_context
    t = load(ctx.params["tutorial_id"])
    lines = t["lines"]
    if ctx.params.get("line_ids"):
        lines = [ln for ln in lines if ln["id"] in set(ctx.params["line_ids"])]
    vid, cloned = t["voice_id"], is_cloned_voice(t["voice_id"])
    ectx = engine_context()

    def synth_items(items):
        return ve.synthesize_batch(vid, items, "en", t["speed"], ectx, cancel=ctx.cancelled)

    res = vo.generate_line_audio(lines, tdir(t["id"]) / "audio", vid, t["speed"], synth_items, cleanup=cloned,
                                 language="en", force=bool(ctx.params.get("force")), cancel=ctx.cancelled,
                                 progress=ctx.progress, batch_all=cloned, log=ctx.log)
    return {"lines": len(res), "_message": f"Voice ready for {len(res)} line(s)"}


@handler("tutorial_render")
def job_tutorial_render(ctx: JobContext) -> dict:
    t = load(ctx.params["tutorial_id"])
    d = tdir(t["id"])
    plan = plan_for(t)
    _, metas = durations(t)
    dsc = t["disclosure"]
    out = d / "output" / f"{safe_filename(t['name']) or 'tutorial'}.mp4"
    rec = vo.render_voiceover(str(d / t["video"]["file"]), plan, metas, str(out), str(d / "work"),
                              resolution=t["resolution"], card_text=dsc["text"] if dsc.get("enabled") else None,
                              card_subtitle=dsc.get("subtitle", ""), cancel=ctx.cancelled, progress=ctx.progress)
    rec["signature"] = signature(t)
    rec["voice_id"] = t["voice_id"]
    atomic_write_json(d / "render.json", rec)
    ctx.log(f"Rendered {rec['duration']} s ({rec['freezes']} pause(s), {rec['frozen_seconds']} s held) -> {out}")
    with SessionLocal() as db:
        log_activity(db, "tutorial", f"Tutorial video '{t['name']}' rendered ({rec['duration']} s)")
    return {"video": rel(out), "_message": f"Tutorial video ready ({rec['duration']:.0f} s)"}


# ------------------------------------------------------------------ cloud (only text + consented sample travel)
class CloudExportIn(BaseModel):
    include_voice_profile: bool = True
    confirm_voice_upload: bool = False


@router.post("/tutorials/{tid}/cloud/export")
def cloud_export(tid: str, body: CloudExportIn, db=Depends(db_dep)):
    t = load(tid)
    if not t["lines"]:
        raise HTTPException(400, "Write the script lines first")
    check_voice(t["voice_id"])
    vprof = None
    if t["voice_id"].startswith("profile:"):
        from ..services import profile_dict
        from .voice import _log_consent
        vp = db.get(VoiceProfile, t["voice_id"].split(":", 1)[1])
        if not vp:
            raise HTTPException(404, "Voice profile not found")
        if not vp.allow_cloud:
            raise HTTPException(400, "This voice profile does not allow cloud processing. Turn on 'Allow cloud processing' "
                                     "for it in Voice Studio first.")
        if not body.confirm_voice_upload:
            raise HTTPException(400, f"Confirm that the voice sample of '{vp.speaker_name}' may be uploaded to Colab/Kaggle.")
        vprof = profile_dict(vp)
        vprof["consent"] = json.loads((DATA_DIR / "Voices" / "profiles" / vp.id / "consent.json").read_text(encoding="utf-8"))
    elif t["voice_id"].startswith(("piper:", "windows:")):
        raise HTTPException(400, "Piper and Windows voices run on this laptop; generate them here instead. In the cloud, "
                                 "use a Kokoro voice or your personal voice.")
    out = export_dir() / f"{safe_filename(t['name'])}_{tid}_{time.strftime('%Y%m%d_%H%M%S')}_voiceover_job.zip"
    man = vo.create_voiceover_job(str(out), t, t["voice_id"], t["speed"], vprof)
    if vprof:
        _log_consent({"event": "sample_exported_for_cloud", "profile_id": vprof["id"], "job_id": man["job_id"],
                      "timestamp": now(), "purpose": "tutorial voiceover"})
    log_activity(db, "cloud_export", f"Exported voiceover job {man['job_id']} for tutorial '{t['name']}'")
    return {"job_id": man["job_id"], "path": rel(out) if str(out).startswith(str(DATA_DIR)) else str(out),
            "absolute_path": str(out), "size_mb": round(out.stat().st_size / 1e6, 2),
            "contains_voice_sample": bool(vprof), "contains_video": False}


@router.post("/tutorials/{tid}/cloud/import")
async def cloud_import(tid: str, file: UploadFile = File(...)):
    from eduanimate_core.packaging import PackageError
    t = load(tid)
    if not (file.filename or "").lower().endswith(".zip"):
        raise HTTPException(400, "Upload the …_voiceover_result.zip from the notebook")
    fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR / "Temp"), suffix=".zip")
    try:
        with os.fdopen(fd, "wb") as f:
            while chunk := await file.read(4 << 20):
                f.write(chunk)
        res = vo.import_voiceover_result(tmp, str(tdir(tid) / "audio"), tid, str(DATA_DIR / "Temp" / f"vo_import_{tid}"))
    except PackageError as e:
        raise HTTPException(422, str(e)) from e
    finally:
        os.unlink(tmp)
    if res["voice"] != t["voice_id"]:
        res["warning"] = (f"The result was made for voice '{res['voice']}', but the tutorial is now set to "
                          f"'{t['voice_id']}'. Switch the voice back to use the imported audio.")
    return {**res, "tutorial": view(t)}


# ------------------------------------------------------------------ combine finished parts into one video
COMBINED = ROOT / "_combined"


class JoinIn(BaseModel):
    ids: list[str]
    name: str = "Full tutorial"


@router.get("/tutorials-combined")
def list_combined():
    out = []
    if COMBINED.exists():
        for f in sorted(COMBINED.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            rec = read_json(f, None)
            if rec and os.path.exists(rec.get("video", "")):
                out.append({**rec, "video": rel(rec["video"]), "subtitles": rel(rec["subtitles"]), "id": f.stem})
    return out


@router.post("/tutorials-combine")
def combine(body: JoinIn):
    if len(body.ids) < 2:
        raise HTTPException(400, "Choose at least two parts")
    for tid in body.ids:
        t = load(tid)
        rec = read_json(tdir(tid) / "render.json", None)
        if not rec or not os.path.exists(rec.get("video", "")):
            raise HTTPException(400, f"'{t['name']}' has no rendered video yet. Render it first.")
        if rec.get("signature") != signature(t):
            raise HTTPException(400, f"'{t['name']}' was changed after its last render. Render it again first, "
                                     "so the combined video has the latest version.")
    jid = manager.submit("tutorial_join", None, {"ids": body.ids, "name": body.name.strip()[:120] or "Full tutorial"},
                         f"Combine {len(body.ids)} tutorial parts")
    return {"job_id": jid}


@handler("tutorial_join")
def job_tutorial_join(ctx: JobContext) -> dict:
    parts = []
    for tid in ctx.params["ids"]:
        rec = read_json(tdir(tid) / "render.json", None)
        parts.append({"video": rec["video"], "subtitles": rec.get("subtitles")})
    name = safe_filename(ctx.params["name"]) or "Full_tutorial"
    jid = time.strftime("%Y%m%d_%H%M%S")
    out = COMBINED / f"{name}_{jid}.mp4"
    rec = vo.join_videos(parts, str(out), str(COMBINED / f"_work_{jid}"), cancel=ctx.cancelled, progress=ctx.progress)
    rec.update({"name": ctx.params["name"], "tutorial_ids": ctx.params["ids"]})
    atomic_write_json(COMBINED / f"{name}_{jid}.json", rec)
    with SessionLocal() as db:
        log_activity(db, "tutorial", f"Combined {len(parts)} tutorial parts into '{ctx.params['name']}' ({rec['duration']:.0f} s)")
    return {"video": rel(out), "_message": f"Combined video ready ({rec['duration'] / 60:.1f} min)"}
