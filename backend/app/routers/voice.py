"""Voice Studio API: standard voices, personal voice profiles (with consent), narration, audio library."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from eduanimate_core import __version__
from eduanimate_core import tts as piper_mod
from eduanimate_core import voice_engines as ve
from eduanimate_core.audio_quality import assess_voice_sample, concat_wavs, convert_to_wav, rmtree_secure
from eduanimate_core.languages import LANGUAGE_MATRIX, check_voice_language, prepare_tts_text, roman_urdu_lexicon
from eduanimate_core.pipeline import narration_summary
from eduanimate_core.utils import new_id, sha256_file

from ..config import DATA_DIR, load_settings
from ..database import Chapter, Project, VoiceProfile, jdump, jload, log_activity, now
from ..jobs import manager
from ..services import engine_context, get_chapter, get_project, profile_dict
from ..storage import pipeline_dirs, rel
from .projects import db_dep

router = APIRouter(prefix="/api", tags=["voice"])

VOICES = DATA_DIR / "Voices"
PROFILES = VOICES / "profiles"
CONSENT_LOG = VOICES / "consent_log.jsonl"
SAMPLE_EXT = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".flac"}
MAX_SAMPLE_MB = 40
PREVIEW_TEXT = {"en": "Hello! This is a preview of the narration voice for your lecture. Speed equals distance divided by time.",
                "roman_ur": "Assalam o alaikum! Yeh aap ke lecture ki awaaz ka preview hai.",
                "ur": "السلام علیکم! یہ آپ کے لیکچر کی آواز کا نمونہ ہے۔",
                "hi": "नमस्ते! यह आपके व्याख्यान की आवाज़ का पूर्वावलोकन है।"}


# ------------------------------------------------------------------ overview
@router.get("/voices")
def voices(db=Depends(db_dep)):
    s = load_settings()
    standard = ve.list_standard_voices(str(VOICES))
    for v in standard:
        v.pop("path", None)
    ids = {v["id"] for v in standard}
    catalog = [{**c, "installed": f"piper:{c['id']}" in ids} for c in piper_mod.VOICE_CATALOG]
    profiles = [profile_dict(p) for p in db.query(VoiceProfile).order_by(VoiceProfile.created_at.desc()).all()]
    for p in profiles:
        p.pop("sample_path", None)
        p.pop("model_dir", None)
    return {"engines": ve.engines_status(str(VOICES), s.get("piper_exe") or None), "standard": standard,
            "piper_catalog": catalog, "kokoro_files": {k: {"file": v[0], "size_mb": v[2]} for k, v in ve.KOKORO_FILES.items()},
            "profiles": profiles, "languages": LANGUAGE_MATRIX, "voices_dir": str(VOICES),
            "defaults": s["voice"]}


@router.get("/languages")
def languages():
    return LANGUAGE_MATRIX


@router.get("/voices/lexicon")
def get_lexicon():
    return roman_urdu_lexicon()


@router.put("/voices/lexicon")
def put_lexicon(body: dict):
    clean = {str(k).strip().lower(): str(v).strip() for k, v in body.items() if str(k).strip() and str(v).strip()}
    VOICES.mkdir(parents=True, exist_ok=True)
    (VOICES / "roman_urdu_lexicon.json").write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"saved": len(clean)}


# ------------------------------------------------------------------ standard voice installs
class PiperDownload(BaseModel):
    voice_id: str
    accept_license: bool = False


@router.post("/voices/piper/download")
def piper_download(body: PiperDownload):
    entry = next((v for v in piper_mod.VOICE_CATALOG if v["id"] == body.voice_id), None)
    if not entry:
        raise HTTPException(404, "Unknown voice")
    if not body.accept_license:
        raise HTTPException(400, f"Please review and accept the licence first: {entry['license']} (~{entry['size_mb']} MB)")
    return {"job_id": manager.submit("voice_download", None, {"voice_id": body.voice_id}, f"Downloading {body.voice_id}")}


@router.post("/voices/kokoro/install")
def kokoro_install(accept_license: bool = False):
    if not accept_license:
        raise HTTPException(400, "Accept the licence first: Kokoro-82M weights Apache-2.0 (≈120 MB download).")
    if not ve.Kokoro.package_available():
        raise HTTPException(400, "The kokoro-onnx Python package is missing. Run setup.bat again.")
    return {"job_id": manager.submit("kokoro_install", None, {}, "Downloading Kokoro voices")}


@router.delete("/voices/standard/{voice_id:path}")
def delete_standard(voice_id: str):
    eng, _, name = voice_id.partition(":")
    if eng == "piper":
        for v in piper_mod.discover_voices(VOICES):
            if v["id"] == name:
                for f in (v["path"], v["path"] + ".json"):
                    Path(f).unlink(missing_ok=True)
                return {"deleted": voice_id}
    if eng == "kokoro":
        shutil.rmtree(ve.Kokoro.dir(VOICES), ignore_errors=True)
        return {"deleted": "all Kokoro voices"}
    raise HTTPException(400, "Only downloaded Piper or Kokoro voices can be deleted here (Windows voices are managed by Windows).")


class PreviewIn(BaseModel):
    voice_id: str
    language: str = "en"
    text: Optional[str] = None
    speed: float = 1.0
    acknowledge_approximation: bool = True


@router.post("/voices/preview")
def preview(body: PreviewIn):
    ctx = engine_context()
    try:
        fam = ve.voice_family(body.voice_id, ctx)
    except ve.EngineError as e:
        raise HTTPException(404, str(e)) from e
    ok, msg = check_voice_language(fam, body.language, body.acknowledge_approximation)
    if not ok:
        raise HTTPException(422, msg)
    text = (body.text or PREVIEW_TEXT.get(body.language, PREVIEW_TEXT["en"]))[:500]
    out = DATA_DIR / "Temp" / f"preview_{int(time.time() * 1000)}.wav"
    try:
        ve.synthesize_batch(body.voice_id, [(prepare_tts_text(text, body.language), str(out))], body.language, body.speed, ctx)
        data = out.read_bytes()
    except ve.EngineError as e:
        raise HTTPException(422, str(e)) from e
    finally:
        out.unlink(missing_ok=True)
    return Response(data, media_type="audio/wav")


# ------------------------------------------------------------------ personal voice profiles
def _store_sample(upload_path: Path, profile_dir: Path) -> tuple[Path, dict]:
    profile_dir.mkdir(parents=True, exist_ok=True)
    _restrict(profile_dir)
    dst = profile_dir / "sample.wav"
    tmp = profile_dir / "sample.tmp.wav"
    convert_to_wav(str(upload_path), str(tmp), rate=24000, max_seconds=300)
    q = assess_voice_sample(str(tmp))
    os.replace(tmp, dst)
    return dst, q


def _restrict(folder: Path) -> None:
    """Limit access to the current Windows user (best effort)."""
    if os.name == "nt":
        user = os.environ.get("USERNAME")
        if user:
            subprocess.run(["icacls", str(folder), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F"],
                           capture_output=True, creationflags=0x08000000)


async def _receive(file: UploadFile) -> Path:
    ext = Path(file.filename or "rec.webm").suffix.lower() or ".webm"
    if ext not in SAMPLE_EXT:
        raise HTTPException(400, f"Unsupported audio type {ext}. Use WAV, MP3 or M4A (or record in the browser).")
    fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR / "Temp"), suffix=ext)
    size = 0
    with os.fdopen(fd, "wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > MAX_SAMPLE_MB * 1024 * 1024:
                f.close()
                os.unlink(tmp)
                raise HTTPException(413, f"Audio file is larger than {MAX_SAMPLE_MB} MB")
            f.write(chunk)
    return Path(tmp)


@router.post("/voice-profiles/analyze")
async def analyze_sample(file: UploadFile = File(...)):
    """Check a sample before it is saved (nothing is stored)."""
    src = await _receive(file)
    out = src.with_suffix(".analysis.wav")
    try:
        convert_to_wav(str(src), str(out), rate=24000, max_seconds=300)
        return assess_voice_sample(str(out))
    except RuntimeError as e:
        raise HTTPException(422, str(e)) from e
    finally:
        src.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def _consent_text(consent_type: str, speaker: str, authorizer: str) -> str:
    if consent_type == "self":
        return (f"I, {speaker}, confirm that this recording is my own voice and I consent to EduAnimate AI creating a "
                f"synthetic voice from it for my educational lectures. I can delete the sample and profile at any time.")
    return (f"I, {authorizer}, confirm that {speaker} has given me explicit permission to record/use their voice and to create "
            f"a synthetic voice from it for educational lectures, and that I can produce this permission on request.")


def _log_consent(event: dict) -> None:
    VOICES.mkdir(parents=True, exist_ok=True)
    with open(CONSENT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


@router.post("/voice-profiles")
async def create_profile(file: UploadFile = File(...), name: str = Form(...), language: str = Form("en"),
                         speaker_name: str = Form(...), consent_type: str = Form(...), authorizer_name: str = Form(""),
                         consent_confirmed: bool = Form(False), engine: str = Form("chatterbox"), db=Depends(db_dep)):
    if not consent_confirmed:
        raise HTTPException(400, "Consent is required. Only your own voice, or a voice you have explicit permission to use, may be cloned.")
    if consent_type not in ("self", "authorized"):
        raise HTTPException(400, "consent_type must be 'self' or 'authorized'")
    if consent_type == "authorized" and not authorizer_name.strip():
        raise HTTPException(400, "Enter your name as the person who obtained the speaker's permission.")
    if language not in LANGUAGE_MATRIX:
        raise HTTPException(400, "Unknown language")
    if language == "ur":
        raise HTTPException(400, "Voice cloning is not available for Urdu: none of the free models with a verified licence "
                                 "(Chatterbox Multilingual, XTTS-v2) supports Urdu. Use a standard Urdu voice in the cloud "
                                 "notebook (MMS-TTS) or write the lecture in Roman Urdu.")
    if engine not in ("chatterbox", "xtts"):
        raise HTTPException(400, "engine must be chatterbox or xtts")
    src = await _receive(file)
    pid = new_id("vp_")
    pdir = PROFILES / pid
    try:
        sample, q = _store_sample(src, pdir)
    except RuntimeError as e:
        rmtree_secure(str(pdir))
        raise HTTPException(422, str(e)) from e
    finally:
        src.unlink(missing_ok=True)  # the original upload is not kept
    if not q["acceptable"]:
        rmtree_secure(str(pdir))
        raise HTTPException(422, "The sample is not suitable for voice cloning: " + " ".join(q["warnings"] or ["too short or too noisy"]))
    statement = _consent_text(consent_type, speaker_name.strip(), authorizer_name.strip() or speaker_name.strip())
    ts = now()
    vp = VoiceProfile(id=pid, name=name.strip()[:120], language=language, speaker_name=speaker_name.strip()[:200],
                      consent_type=consent_type, consent_statement=statement, consent_at=ts, sample_path=str(sample),
                      sample_sha256=sha256_file(sample), quality=jdump(q), engine=engine)
    db.add(vp)
    db.commit()
    record = {"event": "consent_given", "profile_id": pid, "profile_name": vp.name, "speaker_name": vp.speaker_name,
              "consent_type": consent_type, "confirmed_by": authorizer_name.strip() or speaker_name.strip(),
              "statement": statement, "timestamp": ts, "sample_sha256": vp.sample_sha256, "app_version": __version__}
    (pdir / "consent.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    _log_consent(record)
    log_activity(db, "voice_profile", f"Voice profile '{vp.name}' created with recorded consent ({consent_type})")
    d = profile_dict(vp)
    d.pop("sample_path")
    return d


class ProfilePatch(BaseModel):
    name: Optional[str] = None
    engine: Optional[str] = None
    xtts_license_accepted: Optional[bool] = None
    allow_cloud: Optional[bool] = None


@router.patch("/voice-profiles/{pid}")
def patch_profile(pid: str, body: ProfilePatch, db=Depends(db_dep)):
    vp = db.get(VoiceProfile, pid)
    if not vp:
        raise HTTPException(404, "Profile not found")
    if body.name:
        vp.name = body.name.strip()[:120]
    if body.engine:
        if body.engine not in ("chatterbox", "xtts"):
            raise HTTPException(400, "engine must be chatterbox or xtts")
        vp.engine = body.engine
    if body.xtts_license_accepted is not None:
        vp.xtts_license_accepted = int(body.xtts_license_accepted)
    if body.allow_cloud is not None:
        vp.allow_cloud = int(body.allow_cloud)
        _log_consent({"event": "cloud_permission_" + ("granted" if body.allow_cloud else "revoked"), "profile_id": pid, "timestamp": now()})
    vp.updated_at = now()
    db.commit()
    d = profile_dict(vp)
    d.pop("sample_path")
    return d


@router.put("/voice-profiles/{pid}/sample")
async def replace_sample(pid: str, file: UploadFile = File(...), consent_confirmed: bool = Form(False), db=Depends(db_dep)):
    vp = db.get(VoiceProfile, pid)
    if not vp:
        raise HTTPException(404, "Profile not found")
    if not consent_confirmed:
        raise HTTPException(400, f"Confirm again that the new sample is {vp.speaker_name}'s voice used with consent.")
    src = await _receive(file)
    staging = PROFILES / f"{pid}_new"
    try:
        sample, q = _store_sample(src, staging)
    except RuntimeError as e:
        rmtree_secure(str(staging))
        raise HTTPException(422, str(e)) from e
    finally:
        src.unlink(missing_ok=True)
    if not q["acceptable"]:
        rmtree_secure(str(staging))
        raise HTTPException(422, "The new sample is not suitable: " + " ".join(q["warnings"]))
    from eduanimate_core.audio_quality import secure_delete
    secure_delete(vp.sample_path)
    target = PROFILES / pid / "sample.wav"
    os.replace(sample, target)
    rmtree_secure(str(staging))
    vp.sample_path, vp.sample_sha256, vp.quality, vp.updated_at = str(target), sha256_file(target), jdump(q), now()
    db.commit()
    _log_consent({"event": "sample_replaced", "profile_id": pid, "timestamp": vp.updated_at, "sample_sha256": vp.sample_sha256})
    return {"replaced": pid, "quality": q}


@router.get("/voice-profiles/{pid}/sample")
def get_sample(pid: str, db=Depends(db_dep)):
    vp = db.get(VoiceProfile, pid)
    if not vp or not os.path.exists(vp.sample_path):
        raise HTTPException(404, "Sample not found")
    return FileResponse(vp.sample_path, media_type="audio/wav")


@router.get("/voice-profiles/{pid}/consent")
def get_consent(pid: str):
    f = PROFILES / pid / "consent.json"
    if not f.exists():
        raise HTTPException(404, "Consent record not found")
    return json.loads(f.read_text(encoding="utf-8"))


@router.post("/voice-profiles/{pid}/preview")
def profile_preview(pid: str, text: Optional[str] = None, db=Depends(db_dep)):
    vp = db.get(VoiceProfile, pid)
    if not vp:
        raise HTTPException(404, "Profile not found")
    st = ve.clone_status()
    if not st["available"]:
        raise HTTPException(409, "Personal voices are generated by a voice-cloning model that is not installed on this computer. "
                                 "Option 1: run install_voice_cloning.bat (≈3 GB, CPU, slow). Option 2: export a cloud job with this "
                                 "profile (Rendering Center → Cloud) and run the Colab/Kaggle notebook.")
    out = DATA_DIR / "Temp" / f"clone_preview_{int(time.time() * 1000)}.wav"
    try:
        ve.synthesize_batch(f"profile:{pid}", [(prepare_tts_text(text or PREVIEW_TEXT.get(vp.language, PREVIEW_TEXT["en"]), vp.language), str(out))],
                            vp.language, 1.0, engine_context())
        return Response(out.read_bytes(), media_type="audio/wav")
    except ve.EngineError as e:
        raise HTTPException(422, str(e)) from e
    finally:
        out.unlink(missing_ok=True)


@router.delete("/voice-profiles/{pid}")
def delete_profile(pid: str, db=Depends(db_dep)):
    vp = db.get(VoiceProfile, pid)
    if not vp:
        raise HTTPException(404, "Profile not found")
    rmtree_secure(str(PROFILES / pid))
    _log_consent({"event": "profile_and_sample_deleted", "profile_id": pid, "profile_name": vp.name, "timestamp": now()})
    name = vp.name
    db.delete(vp)
    db.commit()
    log_activity(db, "voice_profile", f"Voice profile '{name}' and its voice sample were permanently deleted")
    return {"deleted": pid}


@router.get("/voice-profiles/consent-log")
def consent_log():
    if not CONSENT_LOG.exists():
        return []
    return [json.loads(l) for l in CONSENT_LOG.read_text(encoding="utf-8").splitlines() if l.strip()]


# ------------------------------------------------------------------ narration
class NarrationIn(BaseModel):
    chapter_ids: Optional[list[str]] = None
    voice_id: Optional[str] = None
    speed: float = 1.0
    sentence_pause: float = 0.25
    silent_mode: bool = False
    acknowledge_approximation: bool = False
    force: bool = False


@router.post("/projects/{pid}/narration")
def start_narration(pid: str, body: NarrationIn, db=Depends(db_dep)):
    p = get_project(db, pid)
    chs = db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()
    target = [c for c in chs if not body.chapter_ids or c.id in body.chapter_ids]
    if not target:
        raise HTTPException(400, "No chapters selected")
    na = [c.title for c in target if c.script_status != "approved"]
    if na:
        raise HTTPException(400, "Approve these scripts first: " + ", ".join(na[:5]))
    if not 0.5 <= body.speed <= 2.0:
        raise HTTPException(400, "Speed must be between 0.5 and 2.0")
    if not body.silent_mode:
        if not body.voice_id:
            raise HTTPException(400, "Select a voice. (Silent Video Mode must be chosen explicitly.)")
        ctx = engine_context()
        try:
            fam = ve.voice_family(body.voice_id, ctx)
        except ve.EngineError as e:
            raise HTTPException(400, str(e)) from e
        ok, msg = check_voice_language(fam, p.language, body.acknowledge_approximation)
        if not ok:
            raise HTTPException(400, msg)
        eng = body.voice_id.split(":")[0]
        status = {e["id"]: e for e in ve.engines_status(str(VOICES), load_settings().get("piper_exe") or None)}
        if eng in status and not status[eng]["available"]:
            msg = status[eng]["detail"]
            if eng == "profile":
                msg += " Personal voices can also be generated in the cloud notebook."
            raise HTTPException(400, f"{status[eng]['name']} is not ready: {msg}")
    jid = manager.submit("narration", pid, body.model_dump(), "Narration queued")
    log_activity(db, "narration_started", f"Narration started ({'Silent Video Mode' if body.silent_mode else body.voice_id})", pid)
    return {"job_id": jid}


@router.get("/projects/{pid}/narration")
def narration_status(pid: str, db=Depends(db_dep)):
    get_project(db, pid)
    out = []
    for c in db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all():
        man = narration_summary(pipeline_dirs(pid), c.id)
        sc = jload(c.script, None)
        secs = []
        for s in (sc or {}).get("sections", []):
            m = man.get(s["section_id"])
            secs.append({"section_id": s["section_id"], "title": s.get("title"), "estimated": s.get("estimated_duration"),
                         "audio": rel(m["path"]) if m and os.path.exists(m["path"]) else None,
                         "duration": m["duration"] if m else None, "engine": m["engine"] if m else None,
                         "voice": m.get("voice") if m else None, "sentences": len(m.get("segments", [])) if m else 0})
        full = Path(pipeline_dirs(pid)["audio"]) / c.id / f"{c.id}_full.wav"
        out.append({"chapter_id": c.id, "title": c.title, "status": c.narration_status, "script_status": c.script_status,
                    "sections": secs, "total_audio": round(sum(x["duration"] or 0 for x in secs), 1),
                    "merged_audio": rel(full) if full.exists() else None})
    return out


@router.post("/projects/{pid}/chapters/{cid}/audio/merge")
def merge_chapter_audio(pid: str, cid: str, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    sc = jload(c.script, None)
    man = narration_summary(pipeline_dirs(pid), cid)
    if not sc or any(s["section_id"] not in man for s in sc["sections"]):
        raise HTTPException(400, "Generate narration for every section first")
    pause = float(load_settings().get("section_pause", 0.7))
    out = Path(pipeline_dirs(pid)["audio"]) / cid / f"{cid}_full.wav"
    dur = concat_wavs([(man[s["section_id"]]["path"], pause) for s in sc["sections"]], str(out), 24000)
    return {"audio": rel(out), "duration": round(dur, 2)}


@router.get("/audio-library")
def audio_library(db=Depends(db_dep)):
    out = []
    for p in db.query(Project).order_by(Project.updated_at.desc()).all():
        chapters = []
        for c in db.query(Chapter).filter(Chapter.project_id == p.id).order_by(Chapter.order).all():
            man = narration_summary(pipeline_dirs(p.id), c.id)
            if not man:
                continue
            files = [{"section_id": k, "audio": rel(v["path"]), "duration": v["duration"], "engine": v["engine"], "voice": v.get("voice")}
                     for k, v in man.items() if os.path.exists(v["path"])]
            full = Path(pipeline_dirs(p.id)["audio"]) / c.id / f"{c.id}_full.wav"
            chapters.append({"chapter_id": c.id, "title": c.title, "sections": files,
                             "total": round(sum(f["duration"] for f in files), 1),
                             "voices": sorted({f["voice"] or "?" for f in files}),
                             "merged_audio": rel(full) if full.exists() else None})
        if chapters:
            out.append({"project_id": p.id, "project_name": p.name, "language": p.language, "chapters": chapters})
    return out
