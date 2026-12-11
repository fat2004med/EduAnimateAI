"""Voice engine adapter: one interface for every way EduAnimate can speak.

Voice id format             Engine                          Where it runs
  piper:<model-stem>        Piper TTS (ONNX)                laptop CPU
  kokoro:<voice>            Kokoro-82M (ONNX, Apache-2.0)   laptop CPU
  windows:<voice name>      Windows built-in (SAPI)         laptop, no download
  profile:<profile id>      Personal cloned voice           laptop CPU (optional add-on) or cloud notebook
Cloud-only engines (MMS-TTS, Chatterbox, XTTS-v2 on GPU) are used by cloud_pipeline.py.

Every engine writes 16-bit mono PCM WAV and returns the real audio duration.
Engines never fall back to a different voice or language silently.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
import wave
from pathlib import Path
from typing import Callable

from . import tts as piper_mod

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class EngineError(Exception):
    pass


ENGINE_INFO = {
    "piper": {"name": "Piper TTS", "kind": "standard", "runs": "local CPU", "cloning": False,
              "license": "Engine MIT/GPL; each voice has its own licence (MODEL_CARD)", "download": "≈60 MB per voice",
              "languages": "English and others; Hindi voices may be available; no Urdu"},
    "kokoro": {"name": "Kokoro-82M", "kind": "standard", "runs": "local CPU (ONNX)", "cloning": False,
               "license": "Weights Apache-2.0; uses espeak-ng (GPL-3.0) for phonemes", "download": "≈90 MB model + 28 MB voices",
               "languages": "US/UK English, Hindi, Spanish, French, Italian, Portuguese, Japanese, Chinese; no Urdu"},
    "windows": {"name": "Windows built-in voices", "kind": "standard", "runs": "local (Windows SAPI)", "cloning": False,
                "license": "Included with Windows", "download": "none",
                "languages": "the voices installed in Windows (Settings → Time & Language → Speech)"},
    "profile": {"name": "Personal voice (cloning)", "kind": "cloned", "runs": "local CPU add-on or cloud notebook GPU/CPU",
                "cloning": True, "license": "Chatterbox Multilingual: MIT · XTTS-v2: Coqui Public Model License (non-commercial)",
                "download": "≈2.5–3 GB (PyTorch CPU + model) for the optional local add-on",
                "languages": "Chatterbox: 23 languages incl. English & Hindi · XTTS-v2: 17 incl. English & Hindi · neither lists Urdu"},
}

KOKORO_FILES = {
    "model": ("kokoro-v1.0.int8.onnx", "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx", 92),
    "voices": ("voices-v1.0.bin", "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin", 28),
}
KOKORO_LANG = {"a": ("en-us", "en", "American English"), "b": ("en-gb", "en", "British English"), "h": ("hi", "hi", "Hindi"),
               "e": ("es", "es", "Spanish"), "f": ("fr-fr", "fr", "French"), "i": ("it", "it", "Italian"),
               "p": ("pt-br", "pt", "Portuguese"), "j": ("ja", "ja", "Japanese"), "z": ("cmn", "zh", "Chinese")}
KOKORO_RECOMMENDED = ["af_heart", "af_bella", "am_michael", "am_adam", "bf_emma", "bm_george", "hf_alpha", "hf_beta", "hm_omega", "hm_psi"]


# ================================================================== helpers
def write_wav(path: str, samples, rate: int) -> float:
    """samples: float array in [-1,1] (numpy) -> 16-bit WAV."""
    import numpy as np
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    peak = float(np.abs(x).max()) if x.size else 0.0
    if peak > 1.0:
        x = x / peak
    data = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)
    return x.size / rate


def _download(url: str, target: Path, progress: Callable | None = None, label: str = "", attempts: int = 3) -> None:
    import time
    for k in range(attempts):
        try:
            return _download_once(url, target, progress, label)
        except EngineError:
            if k == attempts - 1:
                raise
            time.sleep(2 * (k + 1))


def _download_once(url: str, target: Path, progress: Callable | None = None, label: str = "") -> None:
    tmp = target.with_suffix(target.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "EduAnimateAI/1.1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while chunk := r.read(1 << 16):
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total, label or target.name)
        os.replace(tmp, target)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise EngineError(f"Download failed ({target.name}): {e}") from e


# ================================================================== Kokoro
class Kokoro:
    _lock = threading.Lock()
    _model = None
    _model_key = None

    @staticmethod
    def dir(voices_dir) -> Path:
        return Path(voices_dir) / "kokoro"

    @classmethod
    def installed(cls, voices_dir) -> bool:
        d = cls.dir(voices_dir)
        return all((d / f[0]).exists() for f in KOKORO_FILES.values())

    @staticmethod
    def package_available() -> bool:
        import importlib.util
        try:
            return importlib.util.find_spec("kokoro_onnx") is not None
        except (ImportError, ValueError):
            return False

    @classmethod
    def install(cls, voices_dir, progress=None) -> None:
        d = cls.dir(voices_dir)
        d.mkdir(parents=True, exist_ok=True)
        for i, (fn, url, _) in enumerate(KOKORO_FILES.values()):
            if not (d / fn).exists():
                _download(url, d / fn, (lambda f, n, i=i: progress((i + f) / 2, n)) if progress else None)

    @classmethod
    def load(cls, voices_dir):
        if not cls.package_available():
            raise EngineError("The kokoro-onnx package is not installed (run setup.bat or: pip install kokoro-onnx).")
        if not cls.installed(voices_dir):
            raise EngineError("Kokoro model files are not installed. Install them in Voice Studio → Standard voices.")
        d = cls.dir(voices_dir)
        key = str(d)
        with cls._lock:
            if cls._model is None or cls._model_key != key:
                from kokoro_onnx import Kokoro as K
                cls._model = K(str(d / KOKORO_FILES["model"][0]), str(d / KOKORO_FILES["voices"][0]))
                cls._model_key = key
            return cls._model

    @classmethod
    def voices(cls, voices_dir) -> list[dict]:
        if not cls.installed(voices_dir):
            return []
        names = KOKORO_RECOMMENDED
        try:
            if cls.package_available():
                names = sorted(cls.load(voices_dir).get_voices())
        except Exception:  # noqa: BLE001
            pass
        out = []
        for n in names:
            lang = KOKORO_LANG.get(n[0])
            if not lang:
                continue
            out.append({"id": f"kokoro:{n}", "engine": "kokoro", "name": n.split("_", 1)[-1].title(),
                        "language_family": lang[1], "language_name": lang[2],
                        "gender": "female" if n[1] == "f" else "male", "recommended": n in KOKORO_RECOMMENDED,
                        "license": "Apache-2.0", "installed": True})
        return out

    @classmethod
    def synth(cls, voices_dir, voice: str, text: str, out: str, speed: float = 1.0) -> float:
        lang = KOKORO_LANG.get(voice[0], ("en-us",))[0]
        model = cls.load(voices_dir)
        with cls._lock:
            samples, sr = model.create(text, voice=voice, speed=max(0.5, min(2.0, speed)), lang=lang)
        return write_wav(out, samples, sr)


# ================================================================== Windows SAPI
_PS_LIST = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $v = $_.VoiceInfo; "
            "'{0}|{1}|{2}' -f $v.Name, $v.Culture.Name, $v.Gender }")
_PS_SPEAK = ("param($voice, $rate, $textFile, $out) Add-Type -AssemblyName System.Speech; "
             "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice($voice); $s.Rate = [int]$rate; "
             "$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
             "$s.SetOutputToWaveFile($out, $fmt); $t = [System.IO.File]::ReadAllText($textFile, [System.Text.Encoding]::UTF8); "
             "$s.Speak($t); $s.Dispose()")


class WindowsVoices:
    _cache: list[dict] | None = None

    @classmethod
    def available(cls) -> bool:
        return os.name == "nt"

    @classmethod
    def voices(cls) -> list[dict]:
        if not cls.available():
            return []
        if cls._cache is not None:
            return cls._cache
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", _PS_LIST], capture_output=True, timeout=30,
                               creationflags=_NO_WINDOW)
            out = []
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                if "|" not in line:
                    continue
                name, culture, gender = (line.split("|") + ["", ""])[:3]
                fam = culture.split("-")[0].lower()
                out.append({"id": f"windows:{name.strip()}", "engine": "windows", "name": name.strip(),
                            "language_family": fam, "language_name": culture, "gender": gender.lower(),
                            "license": "Included with Windows", "installed": True, "recommended": True})
            cls._cache = out
        except Exception:  # noqa: BLE001
            cls._cache = []
        return cls._cache

    @classmethod
    def synth(cls, name: str, text: str, out: str, speed: float = 1.0) -> float:
        if not cls.available():
            raise EngineError("Windows voices are only available on Windows.")
        rate = max(-10, min(10, round((speed - 1.0) * 10)))
        with tempfile.TemporaryDirectory() as td:
            tf = os.path.join(td, "t.txt")
            ps1 = os.path.join(td, "speak.ps1")
            Path(tf).write_text(text, encoding="utf-8")
            Path(ps1).write_text(_PS_SPEAK, encoding="utf-8-sig")
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, name, str(rate), tf, out],
                               capture_output=True, timeout=600, creationflags=_NO_WINDOW)
            if r.returncode != 0 or not os.path.exists(out):
                raise EngineError("Windows voice failed: " + r.stderr.decode("utf-8", "replace")[-300:])
        return piper_mod.wav_duration(out)


# ================================================================== personal voice (local add-on)
ROOT = Path(__file__).resolve().parents[2]
CLONE_VENV_PY = ROOT / (".venv-voice/Scripts/python.exe" if os.name == "nt" else ".venv-voice/bin/python")
CLONE_WORKER = ROOT / "backend" / "voice_clone_worker.py"
_clone_status: dict | None = None


def clone_status(refresh: bool = False) -> dict:
    """Is the optional local cloning add-on installed? (separate .venv-voice so the main app stays light)"""
    global _clone_status
    if _clone_status is not None and not refresh:
        return _clone_status
    py = os.environ.get("EDUANIMATE_CLONE_PYTHON") or str(CLONE_VENV_PY)
    if not os.path.exists(py):
        _clone_status = {"available": False, "engines": [], "detail": "Local cloning add-on not installed "
                         "(run install_voice_cloning.bat, ≈3 GB) — or use the cloud notebook."}
        return _clone_status
    try:
        r = subprocess.run([py, str(CLONE_WORKER), "--probe"], capture_output=True, timeout=120, creationflags=_NO_WINDOW)
        info = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        _clone_status = {"available": bool(info.get("engines")), "engines": info.get("engines", []),
                         "detail": info.get("detail", ""), "python": py, "device": info.get("device", "cpu")}
    except Exception as e:  # noqa: BLE001
        _clone_status = {"available": False, "engines": [], "detail": f"Cloning add-on found but not working: {e}"}
    return _clone_status


def clone_synth_batch(profile: dict, items: list[tuple[str, str]], language: str, engine: str | None = None,
                      cancel: Callable[[], bool] | None = None, timeout: int = 6 * 3600) -> list[float]:
    st = clone_status()
    if not st["available"]:
        raise EngineError(st["detail"])
    engine = engine or profile.get("engine") or st["engines"][0]
    if engine not in st["engines"]:
        raise EngineError(f"Cloning engine '{engine}' is not installed locally (installed: {', '.join(st['engines']) or 'none'}).")
    if engine == "xtts" and not profile.get("xtts_license_accepted"):
        raise EngineError("XTTS-v2 requires accepting the Coqui Public Model License (non-commercial) in the profile settings.")
    with tempfile.TemporaryDirectory() as td:
        job = {"engine": engine, "reference": profile["sample_path"], "language": language,
               "items": [{"text": t, "out": o} for t, o in items], "model_dir": profile.get("model_dir"),
               "xtts_license_accepted": bool(profile.get("xtts_license_accepted"))}
        jf = os.path.join(td, "job.json")
        Path(jf).write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        env = {**os.environ, "PYTHONUTF8": "1"}
        if profile.get("model_dir"):  # keep the large model downloads on the data drive (D:)
            env["HF_HOME"] = os.path.join(profile["model_dir"], "huggingface")
            env["TTS_HOME"] = os.path.join(profile["model_dir"], "coqui")
        proc = subprocess.Popen([st["python"], str(CLONE_WORKER), jf], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, creationflags=_NO_WINDOW)
        import time
        t0 = time.time()
        while proc.poll() is None:
            if cancel and cancel():
                proc.kill()
                from .video import RenderCancelled
                raise RenderCancelled()
            if time.time() - t0 > timeout:
                proc.kill()
                raise EngineError("Voice cloning timed out")
            time.sleep(0.5)
        out, err = proc.communicate()
        if proc.returncode != 0:
            raise EngineError("Voice cloning failed: " + err.decode("utf-8", "replace")[-600:])
        res = json.loads(out.decode("utf-8", "replace").strip().splitlines()[-1])
        if res.get("error"):
            raise EngineError(res["error"])
        return [float(d) for d in res["durations"]]


# ================================================================== registry
class EngineContext:
    def __init__(self, voices_dir: str, piper_exe: str | None = None, profile_lookup: Callable[[str], dict] | None = None):
        self.voices_dir, self.piper_exe, self.profile_lookup = voices_dir, piper_exe, profile_lookup


def list_standard_voices(voices_dir: str) -> list[dict]:
    out = []
    for v in piper_mod.discover_voices(voices_dir):
        out.append({"id": f"piper:{v['id']}", "engine": "piper", "name": v["id"], "language_family": v["language_family"],
                    "language_name": v["language_name"], "quality": v.get("quality"), "size_mb": v["size_mb"],
                    "license": "see MODEL_CARD", "installed": True, "recommended": True, "path": v["path"]})
    out += Kokoro.voices(voices_dir)
    out += WindowsVoices.voices()
    return out


def voice_family(voice_id: str, ctx: EngineContext) -> str:
    eng, _, name = voice_id.partition(":")
    if eng == "kokoro":
        return KOKORO_LANG.get(name[:1], ("", "?"))[1]
    if eng == "profile":
        prof = ctx.profile_lookup(name) if ctx.profile_lookup else None
        return (prof or {}).get("language", "?")
    for v in list_standard_voices(ctx.voices_dir):
        if v["id"] == voice_id:
            return v["language_family"]
    raise EngineError(f"Voice '{voice_id}' is not installed")


def synthesize_batch(voice_id: str, items: list[tuple[str, str]], language: str, speed: float, ctx: EngineContext,
                     cancel: Callable[[], bool] | None = None) -> list[float]:
    """items: [(text, out_wav)] -> durations. Raises EngineError; never substitutes another voice."""
    eng, _, name = voice_id.partition(":")
    durs: list[float] = []
    if eng == "profile":
        prof = ctx.profile_lookup(name) if ctx.profile_lookup else None
        if not prof:
            raise EngineError("Voice profile not found")
        if not prof.get("consent_at"):
            raise EngineError("This voice profile has no consent record and cannot be used.")
        return clone_synth_batch(prof, items, language, cancel=cancel)
    for text, out in items:
        if cancel and cancel():
            from .video import RenderCancelled
            raise RenderCancelled()
        if eng == "piper":
            path = next((v["path"] for v in list_standard_voices(ctx.voices_dir) if v["id"] == voice_id), None)
            if not path:
                raise EngineError(f"Piper voice '{name}' is not installed")
            try:
                durs.append(piper_mod.synthesize_piper(text, path, out, length_scale=1.0 / max(0.5, speed),
                                                       sentence_silence=0.0, piper_exe=ctx.piper_exe))
            except piper_mod.TTSError as e:
                raise EngineError(str(e)) from e
        elif eng == "kokoro":
            durs.append(Kokoro.synth(ctx.voices_dir, name, text, out, speed))
        elif eng == "windows":
            durs.append(WindowsVoices.synth(name, text, out, speed))
        else:
            raise EngineError(f"Unknown voice engine '{eng}'")
    return durs


def engines_status(voices_dir: str, piper_exe: str | None = None) -> list[dict]:
    p = piper_mod.piper_status(piper_exe)
    c = clone_status()
    rows = [
        {**ENGINE_INFO["piper"], "id": "piper", "available": p["available"], "detail": p["detail"],
         "voices": len(piper_mod.discover_voices(voices_dir))},
        {**ENGINE_INFO["kokoro"], "id": "kokoro", "available": Kokoro.package_available() and Kokoro.installed(voices_dir),
         "package": Kokoro.package_available(), "model_installed": Kokoro.installed(voices_dir),
         "detail": ("ready" if Kokoro.installed(voices_dir) and Kokoro.package_available() else
                    "kokoro-onnx package missing (run setup.bat)" if not Kokoro.package_available() else "model not downloaded")},
        {**ENGINE_INFO["windows"], "id": "windows", "available": WindowsVoices.available() and bool(WindowsVoices.voices()),
         "detail": f"{len(WindowsVoices.voices())} voice(s) installed" if WindowsVoices.available() else "Windows only",
         "voices": len(WindowsVoices.voices())},
        {**ENGINE_INFO["profile"], "id": "profile", "available": c["available"], "detail": c["detail"],
         "local_engines": c.get("engines", [])},
    ]
    return rows
