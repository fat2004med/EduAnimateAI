"""Tutorial Voiceover Studio: put a (cloned or standard) voice on a screen recording.

Workflow
  1. The user records the screen WITHOUT speaking and writes timestamped lines
     ("00:12 First, I create a new project.").
  2. Every line is synthesised (sentence by sentence) with the chosen voice; each
     line's audio is cached by a hash of (voice, speed, text), so editing one line
     only regenerates that line.
  3. `plan_timeline` lays the speech over the recording. When a line is longer than
     the stretch of video before the next line, the last frame of that stretch is
     held ("freeze frame") until the speech has finished, so voice and screen never
     drift apart. The plan is computed on the video frame grid, so the audio is
     placed with frame accuracy however many lines there are.
  4. `render_voiceover` cuts the recording into pieces with FFmpeg, adds the freezes
     and an optional disclosure card, drops the recording's own audio, lays the
     narration track under it and adds sentence-timed subtitles.

The recording itself never leaves the computer: the cloud notebook only receives
the script lines (and, with explicit permission, the consented voice sample).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Callable

from .utils import atomic_write_json, read_json

VOICEOVER_JOB_FORMAT = "eduanimate-voiceover-job"
VOICEOVER_RESULT_FORMAT = "eduanimate-voiceover-result"
FORMAT_VERSION = "1.0"
AUDIO_VERSION = 1           # bump to invalidate cached line audio
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi"}
DEFAULT_DISCLOSURE = "The narration in this video is an AI-generated version of my own voice, created with my consent."

Progress = Callable[[float, str], None]


class VoiceoverError(Exception):
    pass


def _noop(p: float, m: str = "") -> None:  # pragma: no cover
    pass


# ------------------------------------------------------------------ timestamps and script text
_TS = re.compile(r"^\s*\[?\(?\s*(\d{1,2}(?::\d{1,2}){1,2}(?:[.,]\d{1,3})?)\s*\]?\)?\s*(?:[-–—:|]\s*)?(.*)$")


def parse_timestamp(s: str | float | int) -> float:
    """'1:05', '01:05.5', '1:02:03' or seconds -> seconds."""
    if isinstance(s, (int, float)):
        if s < 0 or math.isnan(float(s)):
            raise VoiceoverError(f"Invalid time {s}")
        return float(s)
    s = str(s).strip().replace(",", ".")
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    if not 2 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise VoiceoverError(f"Cannot read the time '{s}'. Use mm:ss (for example 01:25) or hh:mm:ss.")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def fmt_timestamp(t: float) -> str:
    t = max(0.0, float(t))
    m, s = divmod(t, 60)
    h, m = divmod(int(m), 60)
    sec = f"{s:04.1f}" if abs(s - round(s)) > 0.05 else f"{int(round(s)):02d}"
    return f"{h}:{m:02d}:{sec}" if h else f"{m:02d}:{sec}"


def parse_script_text(text: str) -> list[dict]:
    """Turn pasted text into lines. A line starting with a timestamp starts a new entry;
    lines without one continue the previous entry (so long paragraphs can wrap)."""
    out: list[dict] = []
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = _TS.match(line)
        if m and m.group(1):
            try:
                t = parse_timestamp(m.group(1))
            except VoiceoverError:
                t = None
            if t is not None:
                out.append({"time": round(t, 2), "text": m.group(2).strip()})
                continue
        if not out:
            raise VoiceoverError(f"The first line needs a timestamp, for example '00:00 {line[:40]}'.")
        out[-1]["text"] = (out[-1]["text"] + " " + line).strip()
    return normalise_lines(out)


def normalise_lines(lines: list[dict]) -> list[dict]:
    """Validate, sort and give every line a stable id."""
    clean = []
    for ln in lines or []:
        text = re.sub(r"\s+", " ", str(ln.get("text", ""))).strip()
        if not text:
            continue
        if len(text) > 1500:
            raise VoiceoverError("A line is longer than 1500 characters; split it into several timestamped lines.")
        t = round(parse_timestamp(ln.get("time", 0)), 2)
        lid = str(ln.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", lid):
            lid = "l" + hashlib.sha1(f"{t}|{text}|{len(clean)}".encode()).hexdigest()[:10]
        clean.append({"id": lid, "time": t, "text": text})
    clean.sort(key=lambda x: x["time"])
    seen = set()
    for ln in clean:  # ids must be unique
        while ln["id"] in seen:
            ln["id"] = ln["id"][:36] + hashlib.sha1(ln["id"].encode()).hexdigest()[:4]
        seen.add(ln["id"])
    return clean


def script_to_text(lines: list[dict]) -> str:
    return "\n".join(f"{fmt_timestamp(ln['time'])} {ln['text']}" for ln in lines)


# ------------------------------------------------------------------ line audio
def line_key(text: str, voice: str, speed: float, sentence_pause: float = 0.25) -> str:
    raw = json.dumps([AUDIO_VERSION, voice, round(float(speed), 2), round(float(sentence_pause), 2), text], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def line_audio(audio_dir: str | Path, key: str) -> dict | None:
    """Cached audio for a line key, or None."""
    meta = read_json(Path(audio_dir) / f"{key}.json", None)
    wav = Path(audio_dir) / f"{key}.wav"
    if meta and wav.exists():
        return {**meta, "path": str(wav)}
    return None


def generate_line_audio(lines: list[dict], audio_dir: str | Path, voice: str, speed: float,
                        synth_items: Callable[[list[tuple[str, str]]], list[float]], cleanup: bool = False,
                        sentence_pause: float = 0.25, language: str = "en", force: bool = False,
                        cancel: Callable[[], bool] | None = None, progress: Progress = _noop,
                        batch_all: bool = False, log: Callable[[str], None] = print) -> dict:
    """Synthesise every line that has no cached audio yet.

    synth_items([(text, out_wav), ...]) -> durations. With batch_all=True every sentence of
    every line is sent in ONE call (the local cloning worker loads its model once per call).
    Each line is checked for real speech; nothing silent is ever accepted.
    Returns {line_id: meta}."""
    from .audio_quality import assert_real_speech, clean_voice, concat_wavs
    from .languages import prepare_tts_text, split_for_tts
    from .video import RenderCancelled

    adir = Path(audio_dir)
    adir.mkdir(parents=True, exist_ok=True)
    seg_dir = adir / "_parts"
    seg_dir.mkdir(exist_ok=True)
    todo = []
    result = {}
    for ln in lines:
        key = line_key(ln["text"], voice, speed, sentence_pause)
        have = None if force else line_audio(adir, key)
        if have:
            result[ln["id"]] = have
        else:
            sents = split_for_tts(ln["text"], language) or [ln["text"]]
            items = [(prepare_tts_text(s, language), str(seg_dir / f"{key}_{k:03d}.wav")) for k, s in enumerate(sents)]
            todo.append((ln, key, sents, items))
    if not todo:
        progress(1.0, "All lines already have audio")
        return result

    def finish(ln, key, sents, items, durs):
        parts, segs, t = [], [], 0.0
        for k, ((_, o), s, d) in enumerate(zip(items, sents, durs)):
            pause = sentence_pause if k < len(items) - 1 else 0.0
            parts.append((o, pause))
            segs.append({"text": s, "start": round(t, 3), "end": round(t + d, 3)})
            t += d + pause
        out = adir / f"{key}.wav"
        tmp = adir / f"{key}.part.wav"
        concat_wavs(parts, str(tmp), 24000)
        if cleanup:
            clean_voice(str(tmp), str(tmp))
        try:
            assert_real_speech(str(tmp), f"Line at {fmt_timestamp(ln['time'])}")
        except ValueError as e:
            tmp.unlink(missing_ok=True)
            raise VoiceoverError(str(e)) from e
        from .tts import wav_duration
        dur = wav_duration(str(tmp))
        os.replace(tmp, out)
        meta = {"key": key, "duration": round(dur, 3), "segments": segs, "voice": voice, "speed": speed,
                "text": ln["text"], "cleaned": cleanup, "created": time.time()}
        atomic_write_json(adir / f"{key}.json", meta)
        for _, o in items:
            Path(o).unlink(missing_ok=True)
        result[ln["id"]] = {**meta, "path": str(out)}

    if batch_all:
        all_items = [it for _, _, _, items in todo for it in items]
        progress(0.02, f"Generating {len(all_items)} sentence(s) for {len(todo)} line(s) in one batch "
                       "(the cloning model loads once; this can take a while on a CPU)")
        durs = synth_items(all_items)
        if len(durs) != len(all_items):
            raise VoiceoverError("The voice engine returned an unexpected number of clips")
        k = 0
        for i, (ln, key, sents, items) in enumerate(todo):
            finish(ln, key, sents, items, durs[k:k + len(items)])
            k += len(items)
            progress(0.9 + 0.1 * (i + 1) / len(todo), f"Checked line {i + 1}/{len(todo)}")
    else:
        for i, (ln, key, sents, items) in enumerate(todo):
            if cancel and cancel():
                raise RenderCancelled()
            progress(i / len(todo), f"Line {i + 1}/{len(todo)} ({fmt_timestamp(ln['time'])})")
            durs = synth_items(items)
            finish(ln, key, sents, items, durs)
    progress(1.0, f"Generated audio for {len(todo)} line(s)")
    log(f"Generated audio for {len(todo)} line(s) with {voice}")
    return result


# ------------------------------------------------------------------ timeline
def plan_timeline(lines: list[dict], durations: dict[str, float], video_duration: float, fps: int = 30,
                  lead: float = 0.15, gap: float = 0.35, card_seconds: float = 0.0) -> dict:
    """Lay speech over the recording, holding frames where a line needs more time.

    Everything is computed in whole frames so the audio stays frame-accurate.
    Returns {"pieces": [...], "lines": [...], "total": seconds, "frames": n, "warnings": [...]}.
    piece: {"kind": "card"|"video", "start_f", "frames_src", "freeze_f"} (source frame range + held frames)
    line:  {"id", "time", "out_start", "duration", "slot", "freeze", "text"}
    """
    if video_duration <= 0:
        raise VoiceoverError("The recording has no duration")
    src_frames = max(1, int(math.floor(video_duration * fps + 1e-6)))
    warnings = []
    ls = sorted(lines, key=lambda x: x["time"])
    marks: list[int] = []
    for ln in ls:
        if ln["time"] >= video_duration:
            raise VoiceoverError(f"The line at {fmt_timestamp(ln['time'])} is after the end of the recording "
                                 f"({fmt_timestamp(video_duration)}).")
        f = int(round(ln["time"] * fps))
        if marks and f <= marks[-1]:
            raise VoiceoverError(f"Two lines start at the same moment ({fmt_timestamp(ln['time'])}). "
                                 "Give each line its own time or merge them.")
        marks.append(f)
    pieces: list[dict] = []
    out_f = 0
    card_f = int(round(card_seconds * fps))
    if card_f:
        pieces.append({"kind": "card", "start_f": 0, "frames_src": 0, "freeze_f": card_f})
        out_f += card_f
    if not ls:
        pieces.append({"kind": "video", "start_f": 0, "frames_src": src_frames, "freeze_f": 0})
        return {"pieces": pieces, "lines": [], "total": (out_f + src_frames) / fps, "frames": out_f + src_frames,
                "fps": fps, "warnings": ["The script has no lines."]}
    if marks[0] > 0:
        pieces.append({"kind": "video", "start_f": 0, "frames_src": marks[0], "freeze_f": 0})
        out_f += marks[0]
    planned = []
    for i, ln in enumerate(ls):
        start = marks[i]
        end = marks[i + 1] if i + 1 < len(ls) else src_frames
        seg = end - start
        d = durations.get(ln["id"])
        need_f = int(math.ceil(((d or 0.0) + lead + gap) * fps)) if d is not None else 0
        freeze = max(0, need_f - seg)
        planned.append({"id": ln["id"], "time": ln["time"], "text": ln["text"], "out_start": round((out_f + lead * fps) / fps, 3),
                        "duration": d, "slot": round(seg / fps, 3), "freeze": round(freeze / fps, 3),
                        "has_audio": d is not None})
        pieces.append({"kind": "video", "start_f": start, "frames_src": seg, "freeze_f": freeze})
        out_f += seg + freeze
        if freeze / fps > 6:
            warnings.append(f"At {fmt_timestamp(ln['time'])} the video will pause for {freeze / fps:.1f} s while the line is "
                            "spoken. Shorten the line or record that step more slowly.")
    missing = sum(1 for p in planned if not p["has_audio"])
    if missing:
        warnings.append(f"{missing} line(s) have no audio yet — generate the voice first.")
    return {"pieces": pieces, "lines": planned, "total": round(out_f / fps, 3), "frames": out_f, "fps": fps,
            "warnings": warnings}


# ------------------------------------------------------------------ rendering
def _ff():
    from .video import tool
    ff = tool("ffmpeg")
    if not ff:
        raise VoiceoverError("FFmpeg not found")
    return ff


def _run(cmd: list[str], timeout: int = 6 * 3600, cancel: Callable[[], bool] | None = None) -> None:
    from .video import RenderCancelled
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
    t0 = time.time()
    while True:
        try:
            _, err = proc.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if (cancel and cancel()) or time.time() - t0 > timeout:
                proc.kill()
                proc.communicate()
                raise RenderCancelled()
    if proc.returncode != 0:
        raise VoiceoverError("FFmpeg error: " + err.decode("utf-8", "replace")[-700:])


def target_size(width: int, height: int, resolution: str = "1080p") -> tuple[int, int]:
    """Keep the recording's aspect ratio; cap the height (screen text stays sharp at 1080p)."""
    cap = {"720p": 720, "1080p": 1080, "source": 4320}.get(resolution, 1080)
    if height > cap:
        width, height = width * cap / height, cap
    w, h = int(round(width / 2)) * 2, int(round(height / 2)) * 2
    return max(2, w), max(2, h)


def make_card(text: str, out_png: str, w: int, h: int, subtitle: str = "") -> str:
    """Disclosure / title card drawn with Pillow (no fonts are downloaded)."""
    from PIL import Image, ImageDraw
    from .fonts import fit_text, get_font
    img = Image.new("RGB", (w, h), (15, 23, 42))
    d = ImageDraw.Draw(img)
    size, rows = fit_text(text, w * 0.8, 4, start=max(18, h // 16), minimum=max(12, h // 40), bold=True)
    f = get_font(size, bold=True)
    lh = int(size * 1.35)
    sub_f = get_font(max(12, size * 6 // 10))
    block = lh * len(rows) + (int(size * 1.4) if subtitle else 0)
    y = (h - block) // 2
    d.rectangle([w * 0.1, y - size, w * 0.1 + max(6, w // 200), y + block - size // 2], fill=(99, 102, 241))
    for r in rows:
        d.text((w * 0.1 + size, y), r, font=f, fill=(241, 245, 249))
        y += lh
    if subtitle:
        d.text((w * 0.1 + size, y + size * 0.3), subtitle, font=sub_f, fill=(148, 163, 184))
    img.save(out_png)
    return out_png


def _encode_args(fps: int, crf: int) -> list[str]:
    return ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(fps),
            "-video_track_timescale", str(fps * 1000)]


def render_piece(source: str, piece: dict, out: str, w: int, h: int, fps: int, crf: int = 22,
                 card_png: str | None = None, cancel=None) -> str:
    ff = _ff()
    n = piece["frames_src"] + piece["freeze_f"]
    tmp = out + ".part.mp4"
    if piece["kind"] == "card":
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-framerate", str(fps), "-i", card_png,
               "-vf", f"scale={w}:{h},format=yuv420p", "-frames:v", str(n), *_encode_args(fps, crf), tmp]
    else:
        start = piece["start_f"] / fps
        hold = (piece["freeze_f"] + 2) / fps  # a little extra; -frames:v cuts exactly
        vf = (f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease:flags=bicubic,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,format=yuv420p,"
              f"tpad=stop_mode=clone:stop_duration={hold:.3f}")
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.4f}",
               "-t", f"{piece['frames_src'] / fps + 0.5:.4f}", "-i", source, "-vf", vf, "-frames:v", str(n), *_encode_args(fps, crf), tmp]
    _run(cmd, cancel=cancel)
    os.replace(tmp, out)
    return out


def _source_sig(source: str) -> str:
    st = os.stat(source)
    return f"{Path(source).name}|{st.st_size}|{int(st.st_mtime)}"


def render_voiceover(source: str, plan: dict, line_meta: dict[str, dict], out_mp4: str, work_dir: str,
                     resolution: str = "1080p", card_text: str | None = None, card_subtitle: str = "",
                     crf: int = 22, cancel: Callable[[], bool] | None = None, progress: Progress = _noop) -> dict:
    """Cut, freeze, concatenate, lay the narration underneath and add subtitles. Returns a record."""
    from .audio_quality import assert_real_speech
    from .subtitles import _two_lines, cues_to_srt
    from .video import RenderCancelled, add_soft_subtitles, build_padded_audio, concat_videos, mux_audio, probe, validate_video

    info = probe(source)
    if not info["video"]:
        raise VoiceoverError("The recording has no video stream")
    fps = plan["fps"]
    missing = [ln for ln in plan["lines"] if not ln["has_audio"] or ln["id"] not in line_meta]
    if missing:
        raise VoiceoverError(f"{len(missing)} line(s) have no generated voice yet (first at "
                             f"{fmt_timestamp(missing[0]['time'])}). Generate the voice first.")
    if not plan["lines"]:
        raise VoiceoverError("Add at least one script line")
    w, h = target_size(int(info["video"]["width"]), int(info["video"]["height"]), resolution)
    wd = Path(work_dir)
    seg_dir = wd / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    card_png = None
    if any(p["kind"] == "card" for p in plan["pieces"]):
        card_png = str(wd / "card.png")
        make_card(card_text or DEFAULT_DISCLOSURE, card_png, w, h, card_subtitle)
    sig = _source_sig(source)
    paths = []
    total_f = sum(p["frames_src"] + p["freeze_f"] for p in plan["pieces"])
    done_f = 0
    for i, p in enumerate(plan["pieces"]):
        if cancel and cancel():
            raise RenderCancelled()
        key_src = json.dumps([sig, p, w, h, fps, crf, (card_text, card_subtitle) if p["kind"] == "card" else None])
        key = hashlib.sha1(key_src.encode()).hexdigest()[:16]
        out = seg_dir / f"{key}.mp4"
        if not out.exists():
            progress(0.85 * done_f / max(1, total_f), f"Cutting part {i + 1}/{len(plan['pieces'])}")
            render_piece(source, p, str(out), w, h, fps, crf, card_png, cancel)
        paths.append(str(out))
        done_f += p["frames_src"] + p["freeze_f"]
    progress(0.86, "Joining the parts")
    silent_video = str(wd / "video_only.mp4")
    concat_videos(paths, silent_video)
    # narration track: silence until each line starts, then the line, padded to the next line
    total = plan["frames"] / fps
    parts: list[tuple[str | None, float]] = []
    t = 0.0
    cues = []
    lines = plan["lines"]
    for i, ln in enumerate(lines):
        meta = line_meta[ln["id"]]
        start = ln["out_start"]
        if start > t:
            parts.append((None, start - t))
            t = start
        nxt = lines[i + 1]["out_start"] if i + 1 < len(lines) else total
        slot = max(meta["duration"], nxt - t)
        parts.append((meta["path"], slot))
        for s in meta.get("segments") or [{"text": ln["text"], "start": 0, "end": meta["duration"]}]:
            cues.append({"start": start + s["start"], "end": start + s["end"], "text": _two_lines(s["text"])})
        t += slot
    if card_png:
        cues.insert(0, {"start": 0.0, "end": min(plan["pieces"][0]["freeze_f"] / fps, 6.0), "text": _two_lines(card_text or DEFAULT_DISCLOSURE)})
    progress(0.9, "Building the narration track")
    wav = str(wd / "narration.wav")
    build_padded_audio(parts, wav)
    Path(out_mp4).parent.mkdir(parents=True, exist_ok=True)
    srt = str(Path(out_mp4).with_suffix(".srt"))
    Path(srt).write_text(cues_to_srt(cues), encoding="utf-8")
    progress(0.94, "Adding narration and subtitles")
    Path(out_mp4).parent.mkdir(parents=True, exist_ok=True)
    with_audio = str(wd / "with_audio.mp4")
    mux_audio(silent_video, wav, with_audio)   # subtitles added separately: -shortest would stop at the last cue
    add_soft_subtitles(with_audio, srt, out_mp4)
    Path(with_audio).unlink(missing_ok=True)
    vinfo = validate_video(out_mp4, expect_duration=total, need_audio=True, tolerance=1.0)
    speech = assert_real_speech(wav, "Tutorial narration")
    Path(silent_video).unlink(missing_ok=True)
    progress(1.0, "Tutorial video ready")
    return {"video": out_mp4, "subtitles": srt, "duration": round(vinfo["duration"], 2), "width": w, "height": h,
            "fps": fps, "lines": len(lines), "freezes": sum(1 for ln in lines if ln["freeze"] > 0),
            "frozen_seconds": round(sum(ln["freeze"] for ln in lines), 1), "speech": speech, "created": time.time()}


# ------------------------------------------------------------------ cloud package (no video inside)
def create_voiceover_job(out_zip: str, tutorial: dict, voice: str, speed: float, voice_profile: dict | None = None) -> dict:
    """Only the script lines travel. The screen recording never leaves the computer."""
    manifest = {"format": VOICEOVER_JOB_FORMAT, "format_version": FORMAT_VERSION, "job_id": f"vo_{time.strftime('%Y%m%d_%H%M%S')}",
                "tutorial_id": tutorial["id"], "tutorial_name": tutorial.get("name", ""), "language": "en",
                "voice": voice, "speed": float(speed), "sentence_pause": 0.25,
                "lines": [{"id": ln["id"], "text": ln["text"], "time": ln["time"],
                           "key": line_key(ln["text"], voice, speed)} for ln in tutorial["lines"]],
                "contains_voice_samples": bool(voice_profile), "contains_video": False,
                "voice_profile": ({"id": voice_profile["id"], "name": voice_profile["name"], "language": voice_profile["language"],
                                   "engine": voice_profile["engine"],
                                   "xtts_license_accepted": voice_profile.get("xtts_license_accepted", False)}
                                  if voice_profile else None),
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    Path(out_zip).parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("voiceover_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        if voice_profile:
            z.write(voice_profile["sample_path"], f"voice_profiles/{voice_profile['id']}/sample.wav")
            z.writestr(f"voice_profiles/{voice_profile['id']}/consent.json",
                       json.dumps(voice_profile["consent"], ensure_ascii=False, indent=1))
    os.replace(tmp, out_zip)
    return manifest


def is_voiceover_job(zip_path: str) -> bool:
    try:
        with zipfile.ZipFile(zip_path) as z:
            return "voiceover_manifest.json" in z.namelist()
    except zipfile.BadZipFile:
        return False


def load_voiceover_job(zip_path: str, dest: str) -> dict:
    from .packaging import PackageError, safe_extract
    safe_extract(zip_path, dest, {".json", ".wav"})
    man = read_json(Path(dest) / "voiceover_manifest.json", None)
    if not man or man.get("format") != VOICEOVER_JOB_FORMAT:
        raise PackageError("Not an EduAnimate voiceover job")
    if man.get("format_version") != FORMAT_VERSION:
        raise PackageError(f"Unsupported voiceover job version {man.get('format_version')}")
    for ln in man.get("lines", []):
        if not re.fullmatch(r"[0-9a-f]{20}", str(ln.get("key", ""))):
            raise PackageError("Invalid line key in voiceover job")
    # same shape as a lecture job, so the notebook's voice selection and cloning cell work unchanged
    return {"kind": "voiceover", "manifest": man, "dir": dest, "content": {"chapters": []}, "scripts": {},
            "settings": {"narration": {"voice": man["voice"], "speed": man["speed"]}}}


def run_voiceover_job(job_zip: str, work_root: str, config: dict | None = None, log: Callable[[str], None] = print) -> str:
    """Cloud notebook: generate every line's audio and pack it into a result ZIP."""
    from .cloud_pipeline import DEFAULT_CONFIG, detect_hardware, select_voice
    from .packaging import sniff_file
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    work_root = Path(work_root)
    ex = work_root / "_voiceover_extract"
    if ex.exists():
        shutil.rmtree(ex)
    job = load_voiceover_job(job_zip, str(ex))
    man = job["manifest"]
    jd = work_root / man["job_id"]
    adir = jd / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    hw = detect_hardware(str(work_root))
    log(f"Voiceover job {man['job_id']} — '{man['tutorial_name']}', {len(man['lines'])} line(s)")
    if cfg.get("voice") not in (None, "job"):
        log(f"Note: CONFIG voice '{cfg['voice']}' is ignored for tutorial voiceovers — the voice chosen in the app "
            f"('{man['voice']}') is used, so the imported audio is labelled correctly.")
    cfg["voice"] = "job"
    cfg["speed"] = man["speed"]
    name, synth, unload = select_voice(cfg, job, "en", hw, log, work_root)
    if synth is None:
        raise VoiceoverError("A tutorial voiceover needs a voice — 'silent' is not allowed here.")
    cloned = name.startswith("profile:")
    lines = [{"id": ln["id"], "text": ln["text"], "time": ln["time"]} for ln in man["lines"]]
    # the app's keys identify the audio; generate under the app's voice id so they match on import
    voice_key, speed = man["voice"], man["speed"]
    t0 = time.time()
    res = generate_line_audio(lines, adir, voice_key, speed, lambda items: [synth(t, o) for t, o in items],
                              cleanup=cloned, language="en", log=log,
                              progress=lambda f, m: log(f"  {m}") if m.startswith("Line") else None)
    if unload:
        unload()
    for ln in man["lines"]:
        meta = res[ln["id"]]
        if meta["key"] != ln["key"]:
            raise VoiceoverError("Internal key mismatch; re-export the job from the app")
        meta["engine"] = name
        atomic_write_json(adir / f"{meta['key']}.json", {k: v for k, v in meta.items() if k != "path"})
    result = {"format": VOICEOVER_RESULT_FORMAT, "format_version": FORMAT_VERSION, "job_id": man["job_id"],
              "tutorial_id": man["tutorial_id"], "voice": voice_key, "engine": name, "speed": speed,
              "keys": [ln["key"] for ln in man["lines"]], "seconds": round(time.time() - t0, 1),
              "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    out = work_root / f"{man['tutorial_id']}_{man['job_id']}_voiceover_result.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr("voiceover_result.json", json.dumps(result, indent=1))
        for k in result["keys"]:
            wav = adir / f"{k}.wav"
            if sniff_file(str(wav)) is not None:
                raise VoiceoverError(f"Audio for line {k} is not a valid WAV")
            z.write(wav, f"audio/{k}.wav")
            z.write(adir / f"{k}.json", f"audio/{k}.json")
    log(f"Voiceover result: {out}")
    return str(out)


def import_voiceover_result(zip_path: str, audio_dir: str, tutorial_id: str, staging: str) -> dict:
    """Validate a result ZIP from the notebook and copy its line audio into the cache."""
    from .audio_quality import assert_real_speech
    from .packaging import PackageError, safe_extract, sniff_file
    if Path(staging).exists():
        shutil.rmtree(staging)
    safe_extract(zip_path, staging, {".json", ".wav"})
    res = read_json(Path(staging) / "voiceover_result.json", None)
    if not res or res.get("format") != VOICEOVER_RESULT_FORMAT:
        raise PackageError("This is not an EduAnimate voiceover result ZIP")
    if res.get("tutorial_id") != tutorial_id:
        raise PackageError("This result belongs to a different tutorial")
    imported = 0
    Path(audio_dir).mkdir(parents=True, exist_ok=True)
    for k in res.get("keys", []):
        if not re.fullmatch(r"[0-9a-f]{20}", k):
            raise PackageError("Invalid line key")
        wav, meta = Path(staging) / "audio" / f"{k}.wav", Path(staging) / "audio" / f"{k}.json"
        if not wav.exists() or not meta.exists() or sniff_file(str(wav)) is not None:
            raise PackageError(f"Line audio {k} missing or invalid")
        try:
            assert_real_speech(str(wav), "Imported line")
        except ValueError as e:
            raise PackageError(str(e)) from e
        m = read_json(meta, {}) or {}
        clean = {"key": k, "duration": float(m.get("duration", 0)), "voice": str(m.get("voice", res.get("voice"))),
                 "speed": float(m.get("speed", 1.0)), "text": str(m.get("text", ""))[:2000],
                 "segments": [{"text": str(s.get("text", ""))[:600], "start": float(s["start"]), "end": float(s["end"])}
                              for s in (m.get("segments") or [])][:200],
                 "cleaned": bool(m.get("cleaned")), "engine": str(res.get("engine", ""))[:80], "created": time.time()}
        from .tts import wav_duration
        clean["duration"] = round(wav_duration(str(wav)), 3)
        shutil.copyfile(wav, Path(audio_dir) / f"{k}.wav")
        atomic_write_json(Path(audio_dir) / f"{k}.json", clean)
        imported += 1
    shutil.rmtree(staging, ignore_errors=True)
    return {"imported": imported, "engine": res.get("engine"), "voice": res.get("voice")}
