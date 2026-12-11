"""Narration: Piper TTS (local, CPU) + honest silent-track fallback.

Piper voices are NOT bundled or auto-downloaded. The user chooses a voice in
Voice Studio, sees its size and licence, and confirms the download.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"

# Curated catalogue. Sizes are approximate; licence details are in each voice's MODEL_CARD
# on Hugging Face (rhasspy/piper-voices) and are shown to the user before download.
VOICE_CATALOG = [
    {"id": "en_US-lessac-medium", "language": "en", "locale": "en_US", "name": "Lessac (US English, female)",
     "path": "en/en_US/lessac/medium", "size_mb": 63, "license": "Blizzard/Lessac dataset licence — research & non-commercial; see MODEL_CARD",
     "github_tar": "https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-lessac-medium.tar.gz"},
    {"id": "en_US-amy-low", "language": "en", "locale": "en_US", "name": "Amy low quality (US English, female, fastest)",
     "path": "en/en_US/amy/low", "size_mb": 63, "license": "See MODEL_CARD (dataset licence applies)",
     "github_tar": "https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-amy-low.tar.gz"},
    {"id": "en_US-amy-medium", "language": "en", "locale": "en_US", "name": "Amy (US English, female)",
     "path": "en/en_US/amy/medium", "size_mb": 63, "license": "See MODEL_CARD (dataset licence applies)"},
    {"id": "en_US-ryan-medium", "language": "en", "locale": "en_US", "name": "Ryan (US English, male)",
     "path": "en/en_US/ryan/medium", "size_mb": 63, "license": "See MODEL_CARD (dataset licence applies)"},
    {"id": "en_GB-alan-medium", "language": "en", "locale": "en_GB", "name": "Alan (UK English, male)",
     "path": "en/en_GB/alan/medium", "size_mb": 63, "license": "See MODEL_CARD (dataset licence applies)"},
    {"id": "en_US-lessac-low", "language": "en", "locale": "en_US", "name": "Lessac low quality (smallest, fastest)",
     "path": "en/en_US/lessac/low", "size_mb": 63, "license": "Blizzard/Lessac dataset licence — see MODEL_CARD"},
    {"id": "hi_IN-pratham-medium", "language": "hi", "locale": "hi_IN", "name": "Pratham (Hindi, male) — availability checked at download",
     "path": "hi/hi_IN/pratham/medium", "size_mb": 63, "license": "See MODEL_CARD", "base": "https://huggingface.co/rhasspy/piper-voices/resolve/main"},
]

LANGUAGE_NOTES = {
    "en": "Supported by English Piper voices.",
    "roman_ur": "No Roman-Urdu Piper voice is known. An English voice can read Roman Urdu, but pronunciation will be imperfect.",
    "ur": "No verified Urdu Piper voice. Use the cloud notebook (MMS-TTS Urdu) or a silent track with subtitles.",
    "hi": "Hindi Piper voices may be available (e.g. hi_IN-*). The voice language is verified before use.",
}


class TTSError(Exception):
    pass


# --------------------------------------------------------------------- discovery
def discover_voices(voices_dir: str | os.PathLike) -> list[dict]:
    out = []
    p = Path(voices_dir)
    if not p.is_dir():
        return out
    for onnx in sorted(p.rglob("*.onnx")):
        cfg_path = Path(str(onnx) + ".json")
        if not cfg_path.exists() or any(part in ("kokoro", "profiles", "models") for part in onnx.relative_to(p).parts[:-1]):
            continue  # not a Piper voice (Piper voices always ship an .onnx.json config)
        cfg = {}
        if cfg_path.exists():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cfg = {}
        lang = (cfg.get("language") or {})
        code = lang.get("code") or lang.get("family") or onnx.stem.split("-")[0]
        out.append({
            "id": onnx.stem,
            "path": str(onnx),
            "config_found": cfg_path.exists(),
            "language_code": code,
            "language_family": (lang.get("family") or code.split("_")[0]).lower(),
            "language_name": lang.get("name_english") or code,
            "quality": (cfg.get("audio") or {}).get("quality") or (onnx.stem.split("-")[-1] if "-" in onnx.stem else ""),
            "sample_rate": (cfg.get("audio") or {}).get("sample_rate", 22050),
            "num_speakers": cfg.get("num_speakers", 1),
            "size_mb": round(onnx.stat().st_size / 1e6, 1),
        })
    return out


def voice_supports_language(voice: dict, language: str) -> tuple[bool, str]:
    fam = voice.get("language_family", "")
    if language == "en":
        return fam == "en", "" if fam == "en" else f"Voice language is '{fam}', not English."
    if language == "roman_ur":
        return fam == "en", LANGUAGE_NOTES["roman_ur"] if fam == "en" else "Use an English voice for Roman Urdu."
    if language == "ur":
        return fam == "ur", "" if fam == "ur" else LANGUAGE_NOTES["ur"]
    if language == "hi":
        return fam == "hi", "" if fam == "hi" else "Selected voice is not a Hindi voice."
    return False, "Unknown language"


def piper_status(piper_exe: str | None = None) -> dict:
    if piper_exe and os.path.exists(piper_exe):
        return {"available": True, "mode": "executable", "detail": piper_exe}
    try:
        import importlib.util
        if importlib.util.find_spec("piper") is not None:
            return {"available": True, "mode": "python", "detail": "piper-tts Python package"}
    except (ImportError, ValueError):
        pass
    exe = shutil.which("piper")
    if exe:
        return {"available": True, "mode": "executable", "detail": exe}
    return {"available": False, "mode": None, "detail": "Install with: pip install piper-tts (see README)"}


def download_voice(entry_id: str, voices_dir: str | os.PathLike, progress=None, timeout: int = 60) -> dict:
    entry = next((v for v in VOICE_CATALOG if v["id"] == entry_id), None)
    if not entry:
        raise TTSError("Unknown voice id")
    base = entry.get("base", HF_BASE)
    dest = Path(voices_dir)
    dest.mkdir(parents=True, exist_ok=True)
    files = [(f"{base}/{entry['path']}/{entry['id']}.onnx.json", dest / f"{entry['id']}.onnx.json"),
             (f"{base}/{entry['path']}/{entry['id']}.onnx", dest / f"{entry['id']}.onnx")]
    try:
        _download_files(files, progress, timeout)
    except TTSError as first:
        if not entry.get("github_tar"):
            raise
        _download_github_tar(entry, dest, progress, timeout, first)
    return {"id": entry["id"], "path": str(dest / f"{entry['id']}.onnx")}


def _download_github_tar(entry: dict, dest: Path, progress, timeout: int, first_error: Exception) -> None:
    """Mirror: the original Piper release tarballs on GitHub (same .onnx/.onnx.json files)."""
    import tarfile
    tmp = dest / f"{entry['id']}.tar.gz.part"
    try:
        _download_files([(entry["github_tar"], tmp)], progress, timeout)
        with tarfile.open(tmp, "r:gz") as tf:
            for m in tf.getmembers():
                name = Path(m.name).name
                if m.isfile() and (name.endswith(".onnx") or name.endswith(".onnx.json") or name == "MODEL_CARD"):
                    target = dest / (f"{entry['id']}.onnx" if name.endswith(".onnx") else
                                     f"{entry['id']}.onnx.json" if name.endswith(".onnx.json") else f"{entry['id']}.MODEL_CARD.txt")
                    with tf.extractfile(m) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
    except Exception as e:  # noqa: BLE001
        raise TTSError(f"Download failed from Hugging Face ({first_error}) and GitHub ({e})") from e
    finally:
        tmp.unlink(missing_ok=True)


def _download_files(files, progress, timeout):
    for url, target in files:
        tmp = target.with_suffix(target.suffix + ".part")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "EduAnimateAI/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(done / total, target.name)
            os.replace(tmp, target)
        except Exception as e:  # noqa: BLE001
            if tmp.exists():
                tmp.unlink()
            raise TTSError(f"Download failed for {target.name}: {e}") from e


# --------------------------------------------------------------------- text prep
_UNITS = [(r"\bm/s²|\bm/s\^2|\bm/s2\b", "metres per second squared"), (r"\bm/s\b", "metres per second"),
          (r"\bkm/h\b", "kilometres per hour"), (r"\bkg\b", "kilograms"), (r"(?<=\d)\s?N\b", " newtons"),
          (r"(?<=\d)\s?cm\b", " centimetres"), (r"(?<=\d)\s?mm\b", " millimetres"), (r"(?<=\d)\s?km\b", " kilometres"),
          (r"(?<=\d)\s?s\b", " seconds"), (r"(?<=\d)\s?m\b", " metres"), (r"(?<=\d)\s?g\b", " grams")]


def speakable(text: str, language: str = "en") -> str:
    """Convert symbols, formulas and units into words that a TTS voice reads naturally."""
    t = text
    if language in ("en", "roman_ur"):
        for pat, rep in _UNITS:
            t = re.sub(pat, rep, t)
        t = t.replace("²", " squared").replace("³", " cubed").replace("½", " one half ")
        t = re.sub(r"\^\s*2\b", " squared", t)
        t = re.sub(r"\^\s*3\b", " cubed", t)
        t = re.sub(r"\^\s*(\w+)", r" to the power \1", t)
        t = re.sub(r"√\s*\(?", " the square root of ", t)
        t = re.sub(r"\s*=\s*", " equals ", t)
        t = re.sub(r"(?<=[\w)])\s*/\s*(?=[\w(])", " divided by ", t)
        t = re.sub(r"\s*[×*·]\s*", " times ", t)
        t = re.sub(r"(?<=[\w)])\s+\+\s+(?=[\w(])", " plus ", t)
        t = re.sub(r"(?<=[\w)])\s+[-−–]\s+(?=[\w(])", " minus ", t)
        t = re.sub(r"≈", " approximately equals ", t)
        t = re.sub(r"≤", " is less than or equal to ", t)
        t = re.sub(r"≥", " is greater than or equal to ", t)
        t = re.sub(r"π", " pi ", t)
        t = re.sub(r"Δ|∆", " delta ", t)
        t = t.replace("e.g.", "for example").replace("i.e.", "that is")
        t = re.sub(r"[()\[\]]", ", ", t)
    t = t.replace("…", ".").replace("—", ", ").replace("–", ", ")
    t = re.sub(r"\s*,\s*(,\s*)+", ", ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


# --------------------------------------------------------------------- audio io
def wav_info(path: str | os.PathLike) -> dict:
    with wave.open(str(path), "rb") as w:
        frames, rate = w.getnframes(), w.getframerate()
        return {"duration": frames / float(rate), "rate": rate, "channels": w.getnchannels(), "width": w.getsampwidth()}


def wav_duration(path: str | os.PathLike) -> float:
    return wav_info(path)["duration"]


def write_silence(path: str | os.PathLike, seconds: float, rate: int = 22050) -> None:
    n = int(round(seconds * rate))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        block = b"\x00\x00" * 4096
        while n > 0:
            k = min(n, 4096)
            w.writeframes(block[: k * 2])
            n -= k


def synthesize_piper(text: str, voice_path: str, out_wav: str, length_scale: float = 1.0,
                     sentence_silence: float = 0.35, speaker: int | None = None, piper_exe: str | None = None,
                     timeout: int = 600) -> float:
    """Generate a WAV file with Piper. Returns the audio duration in seconds."""
    if not os.path.exists(voice_path):
        raise TTSError(f"Voice model not found: {voice_path}")
    status = piper_status(piper_exe)
    if not status["available"]:
        raise TTSError("Piper TTS is not installed. " + status["detail"])
    if status["mode"] == "python":
        cmd = [sys.executable, "-m", "piper"]
    else:
        cmd = [status["detail"]]
    cmd += ["--model", voice_path, "--output_file", out_wav, "--length_scale", f"{length_scale:.2f}",
            "--sentence_silence", f"{sentence_silence:.2f}"]
    if speaker is not None:
        cmd += ["--speaker", str(speaker)]
    Path(out_wav).parent.mkdir(parents=True, exist_ok=True)
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        res = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True, timeout=timeout, creationflags=flags)
    except subprocess.TimeoutExpired as e:
        raise TTSError("Piper timed out") from e
    if res.returncode != 0 or not os.path.exists(out_wav):
        raise TTSError("Piper failed: " + res.stderr.decode("utf-8", "replace")[-500:])
    dur = wav_duration(out_wav)
    if dur < 0.2:
        raise TTSError("Piper produced an empty audio file")
    return dur


def preview_text(language: str) -> str:
    return {"en": "Hello! This is a preview of the narration voice for your lecture.",
            "roman_ur": "Assalam o alaikum! Yeh aap ke lecture ki awaaz ka preview hai.",
            "ur": "السلام علیکم! یہ آپ کے لیکچر کی آواز کا نمونہ ہے۔",
            "hi": "नमस्ते! यह आपके व्याख्यान की आवाज़ का पूर्वावलोकन है।"}.get(language, "Hello!")


def tmp_wav(prefix: str = "tts_") -> str:
    fd, p = tempfile.mkstemp(prefix=prefix, suffix=".wav")
    os.close(fd)
    return p
