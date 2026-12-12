"""High-level, resumable processing steps shared by the backend and notebooks.

Directory layout produced inside `project_dir`:
    audio/<chapter_id>/<section_id>.wav   + audio/<chapter_id>/narration.json (checkpoint)
    scenes/<chapter_id>.json
    render_cache/<chapter_id>/<scene_id>_<hash>.mp4   (scene checkpoints)
    videos/<chapter_id>.mp4, subtitles/<chapter_id>.srt, videos/<chapter_id>.json (chapter checkpoint)
    final/lecture.mp4, final/lecture.srt
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Callable

from . import tts as tts_mod
from .scenes import build_chapter_scenes
from .subtitles import cues_to_srt, merge_srt_files, section_cues
from .utils import atomic_write_json, read_json, sha256_text
from .video import (RESOLUTIONS, RenderCancelled, RenderError, build_padded_audio, concat_videos, mux_audio,
                    render_scene_video, scene_cache_key, validate_video, add_soft_subtitles)

Progress = Callable[[float, str], None]
DIR_KEYS = ("audio", "scenes", "render_cache", "videos", "subtitles", "final", "tmp")


def dirs(project_dir) -> dict[str, Path]:
    """project_dir may be a path (standard sub-folders) or a dict mapping DIR_KEYS -> folders."""
    if isinstance(project_dir, dict):
        return {k: Path(project_dir[k]) for k in DIR_KEYS}
    base = Path(project_dir)
    return {k: base / k for k in DIR_KEYS}
SCENE_PAD = 0.7  # seconds of silence after each narrated section
RENDER_VERSION = 2  # bump when the look/timing of rendered scenes changes (cloud re-renders older videos)


def _noop(p: float, m: str) -> None:  # pragma: no cover
    pass


# ------------------------------------------------------------------ narration
class NarrationError(Exception):
    pass


def narrate_chapter(script: dict, project_dir, voice_id: str | None, language: str = "en", speed: float = 1.0,
                    sentence_pause: float = 0.25, silent_mode: bool = False, engine_ctx=None,
                    acknowledged_approximation: bool = False, force: bool = False, voice_cleanup: bool = True,
                    cancel: Callable[[], bool] | None = None, progress: Progress = _noop,
                    synth: Callable | None = None, synth_name: str = "custom") -> dict:
    """Generate real speech for every section of an approved script.

    * One WAV per section, synthesised sentence by sentence; the exact start/end time of every
      sentence is stored so that subtitles match the speech precisely.
    * Every section is checked for audible speech; failure raises NarrationError (no silent fallback).
    * `silent_mode=True` (explicit user choice only) writes silent tracks of the estimated length.
    * `synth(text, out_wav) -> seconds` replaces the local engines (cloud notebook: MMS / Chatterbox / XTTS).
    Returns the checkpoint manifest {section_id: {...}}.
    """
    from .audio_quality import assert_real_speech, concat_wavs
    from .languages import check_voice_language, prepare_tts_text, split_for_tts
    from . import voice_engines as ve

    cid = script["chapter_id"]
    adir = dirs(project_dir)["audio"] / cid
    adir.mkdir(parents=True, exist_ok=True)
    seg_dir = adir / "segments"
    seg_dir.mkdir(exist_ok=True)
    man_path = adir / "narration.json"
    manifest = read_json(man_path, {}) or {}
    if silent_mode:
        engine, vid = "silent", "silent"
    elif synth:
        engine, vid = synth_name, synth_name
    else:
        if not voice_id:
            raise NarrationError("No voice selected. Choose a voice, or explicitly enable Silent Video Mode.")
        if engine_ctx is None:
            raise NarrationError("Voice engines are not configured")
        fam = ve.voice_family(voice_id, engine_ctx)
        ok, msg = check_voice_language(fam, language, acknowledged_approximation)
        if not ok:
            raise NarrationError(msg)
        engine, vid = voice_id.split(":", 1)[0], voice_id
    sections = script["sections"]
    rate = 24000
    for i, sec in enumerate(sections):
        if cancel and cancel():
            raise RenderCancelled()
        display = split_for_tts(sec["narration"], language)
        key = sha256_text(json.dumps([engine, vid, round(speed, 2), sentence_pause, language, display], ensure_ascii=False))
        out = adir / f"{sec['section_id']}.wav"
        prev = manifest.get(sec["section_id"])
        if prev and out.exists() and not force and (prev.get("key") == key or _same_speech(prev, engine, vid, speed, language, display)):
            continue  # checkpoint hit (also when only the sentence splitting changed: the speech is the same)
        progress(i / len(sections), f"Narrating section {i + 1}/{len(sections)}")
        if silent_mode:
            dur = sec.get("estimated_duration") or 5.0
            tts_mod.write_silence(out, dur, rate)
            total_chars = sum(len(d) for d in display) or 1
            t, segs = 0.0, []
            for d in display:
                ln = dur * len(d) / total_chars
                segs.append({"text": d, "start": round(t, 3), "end": round(t + ln, 3)})
                t += ln
        else:
            items = [(prepare_tts_text(d, language), str(seg_dir / f"{sec['section_id']}_{k:03d}.wav")) for k, d in enumerate(display)]
            try:
                if synth:
                    durs = [synth(t, o) for t, o in items]
                else:
                    durs = ve.synthesize_batch(vid, items, language, speed, engine_ctx, cancel=cancel)
            except RenderCancelled:
                raise
            except Exception as e:  # noqa: BLE001
                raise NarrationError(f"Speech generation failed in section {i + 1} ('{sec.get('title', '')}'): {e}") from e
            parts, segs, t = [], [], 0.0
            for k, ((_, o), d_txt) in enumerate(zip(items, display)):
                d = tts_mod.wav_duration(o)
                pause = sentence_pause if k < len(items) - 1 else 0.0
                parts.append((o, pause))
                segs.append({"text": d_txt, "start": round(t, 3), "end": round(t + d, 3)})
                t += d + pause
            dur = concat_wavs(parts, str(out), rate)
            cleaned = False
            if is_cloned_voice(vid) and voice_cleanup:
                from .audio_quality import clean_voice
                clean_voice(str(out), str(out))
                cleaned = True
            try:
                assert_real_speech(str(out), f"Section {i + 1} narration")
            except ValueError as e:
                raise NarrationError(str(e)) from e
            for _, o in items:
                Path(o).unlink(missing_ok=True)
        manifest[sec["section_id"]] = {"key": key, "path": str(out), "duration": round(dur, 3), "engine": engine,
                                       "voice": vid, "language": language, "speed": speed, "segments": segs,
                                       "cleaned": False if silent_mode else cleaned, "created": time.time()}
        atomic_write_json(man_path, manifest)
    valid = {s["section_id"] for s in sections}
    for k in list(manifest):
        if k not in valid:
            manifest.pop(k)
    atomic_write_json(man_path, manifest)
    progress(1.0, "Narration complete")
    return manifest


def is_cloned_voice(voice_id: str | None) -> bool:
    return bool(voice_id) and str(voice_id).startswith("profile")


def _same_speech(prev: dict, engine, vid, speed, language, display) -> bool:
    segs = prev.get("segments") or []
    return (prev.get("engine") == engine and prev.get("voice") == vid and abs(float(prev.get("speed", 1.0)) - float(speed)) < 1e-6
            and prev.get("language") == language and bool(segs)
            and " ".join(x["text"] for x in segs).split() == " ".join(display).split())


def narration_summary(project_dir, chapter_id: str) -> dict:
    return read_json(dirs(project_dir)["audio"] / chapter_id / "narration.json", {}) or {}


def narration_problems(script: dict, project_dir, silent_mode: bool) -> list[str]:
    """Sections that cannot be rendered as a *narrated* video."""
    narr = narration_summary(project_dir, script["chapter_id"])
    probs = []
    for i, sec in enumerate(script["sections"]):
        n = narr.get(sec["section_id"])
        if not n or not os.path.exists(n["path"]):
            probs.append(f"section {i + 1} has no narration audio")
        elif not silent_mode and n.get("engine") == "silent":
            probs.append(f"section {i + 1} has a silent track")
    return probs


# ------------------------------------------------------------------ rendering
def render_chapter(script: dict, project_dir: str, settings: dict, cancel: Callable[[], bool] | None = None,
                   progress: Progress = _noop, log: Callable[[str], None] = print) -> dict:
    """Render one chapter MP4 + SRT. Uses narration WAVs if present, else silent slots of estimated length."""
    cid = script["chapter_id"]
    D = dirs(project_dir)
    res_key = (settings.get("resolution", "720p"), settings.get("aspect", "16:9"))
    if res_key not in RESOLUTIONS:
        raise RenderError(f"Unsupported resolution {res_key}")
    w, h = RESOLUTIONS[res_key]
    fps = int(settings.get("fps", 25))
    ss = int(settings.get("supersample", 2))
    theme = settings.get("theme", "whiteboard")
    title_card = bool(settings.get("title_card", True))

    silent_mode = bool(settings.get("silent_mode", False))
    pad = float(settings.get("section_pause", SCENE_PAD))
    probs = narration_problems(script, project_dir, silent_mode)
    if probs:
        raise NarrationError(f"Chapter '{script['chapter_title']}' cannot be rendered as a narrated video: "
                             + "; ".join(probs[:5]) + ". Generate narration in Voice Studio"
                             + ("" if silent_mode else ", or explicitly choose Silent Video Mode") + ".")
    narr = narration_summary(project_dir, cid)
    speech = {s_["section_id"]: float(narr[s_["section_id"]]["duration"]) for s_ in script["sections"]}
    wavs = {s_["section_id"]: narr[s_["section_id"]]["path"] for s_ in script["sections"]}
    engines = sorted({narr[s_["section_id"]].get("engine", "?") for s_ in script["sections"]})
    audio_engine = ",".join(engines)
    durations = {k: v + pad for k, v in speech.items()}
    cues = {sid: (narr.get(sid) or {}).get("segments") or [] for sid in speech}
    scenes = build_chapter_scenes(script, durations, settings.get("aspect", "16:9"), theme, title_card, cues=cues)
    atomic_write_json(D["scenes"] / f"{cid}.json", {"chapter_id": cid, "scenes": scenes})

    cache = D["render_cache"] / cid
    cache.mkdir(parents=True, exist_ok=True)
    total = sum(s["duration"] for s in scenes)
    done_t = 0.0
    scene_files = []
    keep = set()
    for i, sc in enumerate(scenes):
        if cancel and cancel():
            raise RenderCancelled()
        key = scene_cache_key(sc, w, h, fps, ss)
        f = cache / f"{sc['scene_id']}_{key}.mp4"
        keep.add(f.name)
        if f.exists() and f.stat().st_size > 1000:
            log(f"[{cid}] scene {i + 1}/{len(scenes)} reused from checkpoint")
        else:
            base = done_t

            def sp(frac, base=base, sc=sc):
                progress(min(0.97, (base + frac * sc["duration"]) / total), f"Rendering scene {i + 1}/{len(scenes)}")

            render_scene_video(sc, str(f), w, h, fps, ss, cancel=cancel, progress=sp)
            log(f"[{cid}] scene {i + 1}/{len(scenes)} rendered ({sc['visual_type']}, {sc['duration']:.1f}s)")
        scene_files.append(str(f))
        done_t += sc["duration"]
        progress(min(0.97, done_t / total), f"Scene {i + 1}/{len(scenes)} done")
    # remove stale cached scenes of this chapter (edited scripts)
    for f in cache.glob("*.mp4"):
        if f.name not in keep:
            f.unlink(missing_ok=True)

    # audio aligned to scene slots
    if settings.get("voice_cleanup", True):  # older cloned narration that was made before cleanup existed
        from .audio_quality import clean_voice
        for sid, ent in narr.items():
            if sid in wavs and is_cloned_voice(ent.get("voice")) and not ent.get("cleaned"):
                cleaned = D["tmp"] / f"{cid}_{sid}_clean.wav"
                D["tmp"].mkdir(parents=True, exist_ok=True)
                wavs[sid] = clean_voice(wavs[sid], str(cleaned))
    parts: list[tuple[str | None, float]] = []
    for sc in scenes:
        parts.append((wavs.get(sc["section_id"]), sc["duration"]))
    vdir, sdir, tmpdir = D["videos"], D["subtitles"], D["tmp"]
    for d_ in (vdir, sdir, tmpdir):
        d_.mkdir(parents=True, exist_ok=True)
    chapter_wav = tmpdir / f"{cid}_audio.wav"
    build_padded_audio(parts, str(chapter_wav))
    if not silent_mode:
        from .audio_quality import assert_real_speech
        try:
            assert_real_speech(str(chapter_wav), "Chapter audio")
        except ValueError as e:
            raise NarrationError(str(e)) from e
    video_only = tmpdir / f"{cid}_video.mp4"
    concat_videos(scene_files, str(video_only))

    # subtitles
    cues = []
    t = 0.0
    for sc in scenes:
        if not sc.get("is_title_card"):
            segs = narr.get(sc["section_id"], {}).get("segments")
            if segs:
                from .subtitles import _two_lines, _chunks
                for sg in segs:
                    pieces = _chunks(sg["text"])
                    span = sg["end"] - sg["start"]
                    tot = sum(len(p) for p in pieces) or 1
                    st = sg["start"]
                    for p in pieces:
                        d = span * len(p) / tot
                        cues.append({"start": t + st, "end": t + st + max(0.3, d - 0.02), "text": _two_lines(p)})
                        st += d
            else:
                cues += section_cues(sc["narration"], t, speech.get(sc["section_id"], sc["duration"] - pad))
        t += sc["duration"]
    srt_path = sdir / f"{cid}.srt"
    srt_path.write_text(cues_to_srt(cues), encoding="utf-8")

    out = vdir / f"{cid}.mp4"
    mux_audio(str(video_only), str(chapter_wav), str(out))
    info = validate_video(out, expect_duration=total, need_audio=True)
    for p in (chapter_wav, video_only):
        p.unlink(missing_ok=True)
    result = {"chapter_id": cid, "video": str(out), "subtitles": str(srt_path), "duration": round(info["duration"], 2),
              "size_bytes": info["size"], "scenes": len(scenes), "audio_engine": audio_engine,
              "resolution": f"{w}x{h}", "fps": fps, "script_hash": sha256_text(str(script["sections"]))[:16],
              "settings_hash": sha256_text(str(sorted(settings.items())))[:16], "completed_at": time.time(),
              "narration_hash": _narr_hash(narr, script), "silent_mode": silent_mode, "render_version": RENDER_VERSION,
              "voices": sorted({narr[s_["section_id"]].get("voice", "?") for s_ in script["sections"]})}
    atomic_write_json(vdir / f"{cid}.json", result)
    progress(1.0, "Chapter complete")
    return result


def _narr_hash(narr: dict, script: dict) -> str:
    return sha256_text(json.dumps([narr.get(s_["section_id"], {}).get("key") for s_ in script["sections"]]))[:16]


def chapter_checkpoint(project_dir, script: dict, settings: dict) -> dict | None:
    """Return the completed-chapter record if it is still valid for this script + settings."""
    rec = read_json(dirs(project_dir)["videos"] / f"{script['chapter_id']}.json")
    if not rec or not os.path.exists(rec.get("video", "")):
        return None
    if rec.get("script_hash") != sha256_text(str(script["sections"]))[:16]:
        return None
    if rec.get("settings_hash") != sha256_text(str(sorted(settings.items())))[:16]:
        return None
    if rec.get("narration_hash") != _narr_hash(narration_summary(project_dir, script["chapter_id"]), script):
        return None
    return rec


def combine_lecture(chapter_results: list[dict], project_dir: str, title: str = "lecture") -> dict:
    fdir = dirs(project_dir)["final"]
    fdir.mkdir(parents=True, exist_ok=True)
    videos = [r["video"] for r in chapter_results]
    out_tmp = fdir / "lecture_nosubs.mp4"
    concat_videos(videos, str(out_tmp))
    parts, off = [], 0.0
    for r in chapter_results:
        parts.append((Path(r["subtitles"]).read_text(encoding="utf-8"), off))
        off += r["duration"]
    srt = fdir / "lecture.srt"
    srt.write_text(merge_srt_files(parts), encoding="utf-8")
    out = fdir / "lecture.mp4"
    try:
        add_soft_subtitles(str(out_tmp), str(srt), str(out))
        out_tmp.unlink(missing_ok=True)
    except RenderError:
        shutil.move(str(out_tmp), str(out))  # subtitles stay available as the .srt sidecar
    info = validate_video(out, expect_duration=off, need_audio=True, tolerance=2.5)
    res = {"video": str(out), "subtitles": str(srt), "duration": round(info["duration"], 2), "size_bytes": info["size"],
           "chapters": [r["chapter_id"] for r in chapter_results], "completed_at": time.time()}
    atomic_write_json(fdir / "lecture.json", res)
    return res
