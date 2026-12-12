"""Audio analysis: real-speech verification and voice-sample quality assessment.

Pure Python + `array` (no numpy needed on the laptop).
"""
from __future__ import annotations

import array
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave

FRAME_MS = 30
SPEECH_RMS_DBFS = -42.0      # a narrated section must have frames louder than this
MIN_SPEECH_RATIO = 0.15      # ...in at least 15% of its duration
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _samples(path: str) -> tuple[array.array, int]:
    with wave.open(path, "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError("expected 16-bit PCM WAV")
    a = array.array("h")
    a.frombytes(raw)
    if sys.byteorder == "big":
        a.byteswap()
    if ch > 1:
        a = array.array("h", (a[i] for i in range(0, len(a), ch)))
    return a, rate


def _dbfs(rms: float) -> float:
    return -120.0 if rms <= 0 else 20 * math.log10(rms / 32768.0)


def frame_levels(path: str) -> tuple[list[float], int]:
    a, rate = _samples(path)
    hop = max(1, int(rate * FRAME_MS / 1000))
    try:  # fast path (numpy is installed with Piper/onnxruntime)
        import numpy as np
        x = np.frombuffer(a.tobytes(), dtype=np.int16).astype(np.float64)
        n = len(x) // hop
        if n == 0:
            return [], rate
        rms = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
        with np.errstate(divide="ignore"):
            db = np.where(rms > 0, 20 * np.log10(np.maximum(rms, 1e-9) / 32768.0), -120.0)
        return [float(v) for v in db], rate
    except ImportError:
        pass
    levels = []
    for i in range(0, len(a) - hop + 1, hop):
        seg = a[i:i + hop]
        s = 0
        for v in seg:
            s += v * v
        levels.append(_dbfs(math.sqrt(s / hop)))
    return levels, rate


def speech_stats(path: str) -> dict:
    levels, rate = frame_levels(path)
    if not levels:
        return {"duration": 0.0, "speech_ratio": 0.0, "peak_dbfs": -120.0, "has_speech": False}
    a, _ = _samples(path)
    peak = max(abs(min(a)), abs(max(a))) if len(a) else 0
    voiced = [l for l in levels if l > SPEECH_RMS_DBFS]
    ratio = len(voiced) / len(levels)
    return {"duration": round(len(a) / rate, 3), "speech_ratio": round(ratio, 3),
            "peak_dbfs": round(_dbfs(peak), 1), "has_speech": ratio >= MIN_SPEECH_RATIO}


def assert_real_speech(path: str, label: str = "audio") -> dict:
    """Raise if a narration file is silent or nearly silent."""
    st = speech_stats(path)
    if not st["has_speech"]:
        raise ValueError(f"{label} contains no audible speech (only {st['speech_ratio'] * 100:.0f}% voiced frames). "
                         "The voice engine produced silence — check the voice/language combination.")
    return st


def assess_voice_sample(path: str) -> dict:
    """Quality assessment for a voice-cloning reference sample (mono 16-bit WAV)."""
    levels, rate = frame_levels(path)
    a, _ = _samples(path)
    dur = len(a) / rate if rate else 0
    res = {"duration": round(dur, 2), "sample_rate": rate, "warnings": [], "score": 0, "verdict": "poor"}
    if not levels:
        res["warnings"].append("The recording is empty.")
        return res
    peak = max(abs(min(a)), abs(max(a)))
    try:
        import numpy as np
        xa = np.frombuffer(a.tobytes(), dtype=np.int16)
        clipped = float(((xa >= 32700) | (xa <= -32700)).mean())
    except ImportError:
        clipped = sum(1 for v in a if v >= 32700 or v <= -32700) / len(a)
    srt = sorted(levels)
    noise = sum(srt[: max(1, len(srt) // 10)]) / max(1, len(srt) // 10)           # quietest 10%
    speech_frames = [l for l in levels if l > noise + 12]
    speech = sum(sorted(levels)[-max(1, len(srt) // 2):]) / max(1, len(srt) // 2)  # loudest 50%
    snr = speech - noise
    speech_ratio = len(speech_frames) / len(levels)
    res.update({"peak_dbfs": round(_dbfs(peak), 1), "noise_floor_dbfs": round(noise, 1), "speech_level_dbfs": round(speech, 1),
                "snr_db": round(snr, 1), "clipping_pct": round(clipped * 100, 3), "speech_ratio": round(speech_ratio, 2)})
    score = 100
    if dur < 6:
        res["warnings"].append(f"Sample is only {dur:.1f} s. Record at least 10–30 seconds of clear speech.")
        score -= 45
    elif dur < 10:
        res["warnings"].append("Sample is short; 10–30 seconds gives better voice similarity.")
        score -= 15
    if dur > 300:
        res["warnings"].append("Sample is longer than 5 minutes; only the first part will be used.")
    if snr < 15:
        res["warnings"].append(f"High background noise (estimated signal-to-noise {snr:.0f} dB). Record in a quiet room.")
        score -= 35
    elif snr < 25:
        res["warnings"].append(f"Some background noise detected (estimated SNR {snr:.0f} dB).")
        score -= 12
    if clipped > 0.001:
        res["warnings"].append("The recording is distorted (clipping). Move further from the microphone or lower the input gain.")
        score -= 25
    if speech < -35:
        res["warnings"].append("The voice is very quiet. Speak closer to the microphone.")
        score -= 20
    if speech_ratio < 0.4:
        res["warnings"].append("Large parts of the sample are silence. Trim pauses or speak continuously.")
        score -= 15
    score = max(0, min(100, score))
    res["score"] = score
    res["verdict"] = "good" if score >= 75 else ("usable" if score >= 50 else "poor")
    # hard requirements for a cloning reference
    res["acceptable"] = dur >= 6 and snr >= 10 and clipped <= 0.01 and speech_ratio >= 0.25
    if dur < 6:
        res["verdict"] = "poor"
    return res


def convert_to_wav(src: str, dst: str, rate: int = 24000, max_seconds: float | None = None) -> str:
    """Decode WAV/MP3/M4A/WebM/OGG to mono 16-bit PCM using FFmpeg."""
    from .video import tool
    ff = tool("ffmpeg")
    if not ff:
        raise RuntimeError("FFmpeg is required to read this audio file")
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vn", "-ac", "1", "-ar", str(rate), "-sample_fmt", "s16"]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd.append(dst)
    r = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=_NO_WINDOW)
    if r.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("Could not decode the audio file: " + r.stderr.decode("utf-8", "replace")[-300:])
    return dst


def concat_wavs(parts: list[tuple[str | None, float]], out: str, rate: int) -> float:
    """parts: [(wav path or None for silence, seconds of silence AFTER the part)] -> single WAV at `rate`."""
    from .video import normalise_wav
    total = 0
    with wave.open(out, "wb") as o:
        o.setnchannels(1)
        o.setsampwidth(2)
        o.setframerate(rate)
        with tempfile.TemporaryDirectory() as td:
            for i, (p, pause) in enumerate(parts):
                if p:
                    q = normalise_wav(p, os.path.join(td, f"{i}.wav"), rate)
                    with wave.open(q, "rb") as w:
                        data = w.readframes(w.getnframes())
                        o.writeframes(data)
                        total += len(data) // 2
                n = int(round(pause * rate))
                o.writeframes(b"\x00\x00" * n)
                total += n
    return total / rate


def secure_delete(path: str) -> None:
    """Overwrite then remove a file (best effort on SSDs; prevents casual recovery)."""
    try:
        size = os.path.getsize(path)
        with open(path, "r+b") as f:
            f.write(os.urandom(min(size, 64 * 1024 * 1024)))
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    try:
        os.remove(path)
    except OSError:
        pass


def rmtree_secure(folder: str) -> None:
    if not os.path.isdir(folder):
        return
    for root, _, files in os.walk(folder):
        for f in files:
            secure_delete(os.path.join(root, f))
    shutil.rmtree(folder, ignore_errors=True)


VOICE_CLEANUP_FILTER = (
    "highpass=f=70,"                       # rumble / handling noise
    "afftdn=nr=16:nf=-40:tn=1,"            # broadband noise reduction that tracks the noise (hiss)
    "loudnorm=I=-18:TP=-1.5:LRA=11"        # even loudness across sections
)  # then an adaptive gate (adaptive_gate) quietens breaths and noise between words


def clean_voice(src: str, dst: str) -> str:
    """Reduce hiss and audible breathing between phrases in (cloned) narration. Keeps the duration unchanged,
    so sentence timings and subtitles stay correct."""
    from .video import tool
    ff = tool("ffmpeg")
    if not ff:
        raise RuntimeError("FFmpeg is required for voice cleanup")
    with wave.open(src, "rb") as w:
        rate, n = w.getframerate(), w.getnframes()
    tmp = dst + ".clean.wav"
    r = subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-af", VOICE_CLEANUP_FILTER,
                        "-ar", str(rate), "-ac", "1", "-sample_fmt", "s16", tmp], capture_output=True, timeout=600,
                       creationflags=_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError("Voice cleanup failed: " + r.stderr.decode("utf-8", "replace")[-300:])
    adaptive_gate(tmp)
    # pad/trim to the exact original length
    with wave.open(tmp, "rb") as w:
        data = w.readframes(w.getnframes())
    need = n * 2
    data = data[:need] + b"\x00" * max(0, need - len(data))
    with wave.open(dst, "wb") as o:
        o.setnchannels(1)
        o.setsampwidth(2)
        o.setframerate(rate)
        o.writeframes(data)
    os.remove(tmp)
    return dst


def adaptive_gate(path: str, reduce_db: float = 22.0, hold_s: float = 0.12, ramp_s: float = 0.015) -> None:
    """Attenuate everything that is clearly quieter than the voice (breaths, hiss, room noise between words).
    Thresholds come from this recording's own levels, so soft speech is kept. In place, same length."""
    import numpy as np
    with wave.open(path, "rb") as w:
        rate, n = w.getframerate(), w.getnframes()
        x = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float32) / 32768.0
    hop = max(1, int(rate * 0.01))
    m = len(x) // hop
    if m < 20:
        return
    rms = np.sqrt((x[: m * hop].reshape(m, hop) ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    floor, speech = np.percentile(db, 10), np.percentile(db, 80)
    if speech - floor < 10:      # no clear gap between voice and noise: leave it alone
        return
    thr = min(floor + 0.45 * (speech - floor), speech - 14)
    open_ = db > thr
    hold = int(hold_s / 0.01)
    if hold:                     # keep word endings: stay open a little after the voice stops
        k = np.convolve(open_.astype(np.float32), np.ones(hold + 1), mode="full")[:m]
        open_ = k > 0
        pre = np.convolve(open_[::-1].astype(np.float32), np.ones(4), mode="full")[:m][::-1]
        open_ = pre > 0          # ...and open ~30 ms before it starts
    g = np.where(open_, 1.0, 10 ** (-reduce_db / 20)).astype(np.float32)
    r = max(1, int(ramp_s / 0.01))
    g = np.convolve(g, np.ones(r) / r, mode="same")
    gain = np.repeat(g, hop)
    gain = np.concatenate([gain, np.full(len(x) - len(gain), gain[-1] if len(gain) else 1.0, dtype=np.float32)])
    y = (np.clip(x * gain, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as o:
        o.setnchannels(1)
        o.setsampwidth(2)
        o.setframerate(rate)
        o.writeframes(y.tobytes())
