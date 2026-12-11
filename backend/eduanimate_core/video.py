"""FFmpeg-based video rendering: scene -> chapter -> final lecture.

Memory: frames are streamed to FFmpeg's stdin one by one (never stored).
Disk: each finished scene is cached as a small MP4 keyed by a content hash,
so interrupted renders resume and unchanged scenes are never re-rendered.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Callable

from .rasterizer import SceneRenderer
from .utils import stable_hash

RESOLUTIONS = {
    ("720p", "16:9"): (1280, 720), ("1080p", "16:9"): (1920, 1080),
    ("720p", "9:16"): (720, 1280), ("1080p", "9:16"): (1080, 1920),
}
AUDIO_RATE = 24000
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class RenderError(Exception):
    pass


class RenderCancelled(Exception):
    pass


_ffmpeg_override: dict[str, str | None] = {"ffmpeg": None, "ffprobe": None}


def set_ffmpeg_dir(path: str | None) -> None:
    for name in ("ffmpeg", "ffprobe"):
        _ffmpeg_override[name] = None
        if path:
            for cand in (Path(path) / f"{name}.exe", Path(path) / name, Path(path) / "bin" / f"{name}.exe"):
                if cand.exists():
                    _ffmpeg_override[name] = str(cand)
                    break


def tool(name: str) -> str | None:
    if _ffmpeg_override.get(name):
        return _ffmpeg_override[name]
    exe = shutil.which(name)
    if exe:
        return exe
    here = Path(__file__).resolve().parents[2] / "tools" / "ffmpeg" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    return str(here) if here.exists() else None


def ffmpeg_status() -> dict:
    ff = tool("ffmpeg")
    if not ff:
        return {"available": False, "detail": "FFmpeg not found. Install it (see README) or set its folder in Settings."}
    try:
        out = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True, timeout=15, creationflags=_NO_WINDOW)
        first = out.stdout.decode("utf-8", "replace").splitlines()[0]
        enc = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, timeout=15, creationflags=_NO_WINDOW)
        has264 = b"libx264" in enc.stdout
        return {"available": True, "detail": first, "path": ff, "libx264": has264, "ffprobe": bool(tool("ffprobe"))}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "detail": f"FFmpeg failed to run: {e}"}


def _run(cmd: list[str], timeout: int = 3600) -> None:
    res = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise RenderError(f"FFmpeg error: {res.stderr.decode('utf-8', 'replace')[-800:]}")


def probe(path: str | os.PathLike) -> dict:
    fp = tool("ffprobe")
    if not fp:
        raise RenderError("ffprobe not found")
    res = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
                          "-of", "json", str(path)], capture_output=True, timeout=60, creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise RenderError(f"ffprobe failed: {res.stderr.decode('utf-8', 'replace')[-300:]}")
    data = json.loads(res.stdout or b"{}")
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {"duration": float(data.get("format", {}).get("duration") or 0), "size": int(data.get("format", {}).get("size") or 0),
            "video": v, "audio": a}


def validate_video(path: str | os.PathLike, expect_duration: float | None = None, need_audio: bool = True,
                   tolerance: float = 1.5) -> dict:
    if not os.path.exists(path) or os.path.getsize(path) < 1000:
        raise RenderError(f"Video file missing or empty: {path}")
    info = probe(path)
    if not info["video"]:
        raise RenderError("Video has no video stream")
    if need_audio and not info["audio"]:
        raise RenderError("Video has no audio stream")
    if expect_duration and abs(info["duration"] - expect_duration) > tolerance:
        raise RenderError(f"Video duration {info['duration']:.2f}s differs from expected {expect_duration:.2f}s")
    return info


def estimate_size_mb(duration_s: float, resolution: str = "720p") -> float:
    """Whiteboard-style content compresses well; conservative estimate incl. audio."""
    kbps = 400 if resolution == "720p" else 800
    return round(duration_s * (kbps + 128) / 8 / 1024, 1)


# ------------------------------------------------------------------ scene video
def scene_cache_key(scene: dict, w: int, h: int, fps: int, supersample: int) -> str:
    return stable_hash({"scene": scene, "w": w, "h": h, "fps": fps, "ss": supersample, "v": 2})


def render_scene_video(scene: dict, out_path: str, w: int, h: int, fps: int = 25, supersample: int = 2,
                       crf: int = 23, cancel: Callable[[], bool] | None = None,
                       progress: Callable[[float], None] | None = None) -> str:
    ff = tool("ffmpeg")
    if not ff:
        raise RenderError("FFmpeg not found")
    n_frames = max(1, int(round(scene["duration"] * fps)))
    out_path = str(out_path)
    tmp = out_path + ".part.mp4"
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
           "-crf", str(crf), "-pix_fmt", "yuv420p", "-g", str(fps * 4), "-movflags", "+faststart", tmp]
    errlog = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errlog, creationflags=_NO_WINDOW)
    renderer = SceneRenderer(scene, w, h, supersample)
    try:
        for i in range(n_frames):
            if cancel and i % fps == 0 and cancel():
                raise RenderCancelled()
            proc.stdin.write(renderer.render_rgb(i / fps))  # type: ignore[union-attr]
            if progress and i % (fps * 2) == 0:
                progress(i / n_frames)
        proc.stdin.close()  # type: ignore[union-attr]
        rc = proc.wait(timeout=600)
    except (RenderCancelled, BrokenPipeError, OSError) as e:
        proc.kill()
        proc.wait()
        if os.path.exists(tmp):
            os.unlink(tmp)
        if isinstance(e, RenderCancelled):
            raise
        errlog.seek(0)
        raise RenderError(f"FFmpeg pipe error: {errlog.read().decode('utf-8', 'replace')[-500:]}") from e
    if rc != 0:
        errlog.seek(0)
        msg = errlog.read().decode("utf-8", "replace")[-800:]
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise RenderError(f"FFmpeg failed: {msg}")
    os.replace(tmp, out_path)
    return out_path


# ------------------------------------------------------------------ audio
def normalise_wav(src: str, dst: str, rate: int = AUDIO_RATE) -> str:
    """Ensure mono 16-bit PCM at `rate` (uses FFmpeg only when needed)."""
    try:
        with wave.open(src, "rb") as w:
            ok = w.getframerate() == rate and w.getnchannels() == 1 and w.getsampwidth() == 2
    except (wave.Error, EOFError):
        ok = False
    if ok:
        if src != dst:
            shutil.copyfile(src, dst)
        return dst
    ff = tool("ffmpeg")
    if not ff:
        raise RenderError("FFmpeg is required to convert audio")
    _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", str(rate), "-sample_fmt", "s16", dst])
    return dst


def build_padded_audio(parts: list[tuple[str | None, float]], out_wav: str, rate: int = AUDIO_RATE) -> float:
    """parts: [(wav_path or None, slot_duration)] -> one WAV where each part fills exactly its slot."""
    total = 0
    with wave.open(out_wav, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        for path, slot in parts:
            slot_frames = int(round(slot * rate))
            written = 0
            if path:
                norm = path
                with tempfile.TemporaryDirectory() as td:
                    with wave.open(path, "rb") as w:
                        good = w.getframerate() == rate and w.getnchannels() == 1 and w.getsampwidth() == 2
                    if not good:
                        norm = normalise_wav(path, os.path.join(td, "n.wav"), rate)
                    with wave.open(norm, "rb") as w:
                        while written < slot_frames:
                            chunk = w.readframes(min(8192, slot_frames - written))
                            if not chunk:
                                break
                            out.writeframes(chunk)
                            written += len(chunk) // 2
            pad = slot_frames - written
            while pad > 0:
                k = min(pad, 8192)
                out.writeframes(b"\x00\x00" * k)
                pad -= k
            total += slot_frames
    return total / rate


def concat_videos(paths: list[str], out_path: str) -> str:
    ff = tool("ffmpeg")
    if not ff:
        raise RenderError("FFmpeg not found")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for p in paths:
            f.write("file '" + str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''") + "'\n")
        lst = f.name
    tmp = out_path + ".part.mp4"
    try:
        _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
              "-movflags", "+faststart", tmp])
        os.replace(tmp, out_path)
    finally:
        os.unlink(lst)
        if os.path.exists(tmp):
            os.unlink(tmp)
    return out_path


def mux_audio(video: str, audio: str, out_path: str, subtitles: str | None = None) -> str:
    ff = tool("ffmpeg")
    if not ff:
        raise RenderError("FFmpeg not found")
    tmp = out_path + ".part.mp4"
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-i", audio]
    if subtitles:
        cmd += ["-i", subtitles]
    cmd += ["-map", "0:v:0", "-map", "1:a:0"]
    if subtitles:
        cmd += ["-map", "2:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", tmp]
    _run(cmd)
    os.replace(tmp, out_path)
    return out_path


def add_soft_subtitles(video: str, srt: str, out_path: str) -> str:
    ff = tool("ffmpeg")
    tmp = out_path + ".part.mp4"
    _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-i", srt, "-map", "0:v", "-map", "0:a", "-map", "1:s",
          "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text", "-movflags", "+faststart", tmp])
    os.replace(tmp, out_path)
    return out_path
