"""Voice-cloning engines (PyTorch). Imported ONLY in the optional .venv-voice add-on or in the cloud notebook.

Verified facts (model cards, Dec 2026):
  chatterbox  Resemble AI Chatterbox Multilingual — MIT licence; 23 languages: ar da de el en es fi fr he hi it ja ko
              ms nl no pl pt ru sv sw tr zh. No Urdu. Output contains Resemble's imperceptible PerTh watermark.
              ~0.5B parameters; GPU recommended, CPU works but is slow.
  xtts        Coqui XTTS-v2 (maintained `coqui-tts` fork) — Coqui Public Model License, NON-COMMERCIAL use only;
              17 languages: en es fr de it pt pl tr ru nl cs ar zh-cn hu ko ja hi. No Urdu. ~2 GB model, 6+ s reference.
"""
from __future__ import annotations

import gc
import os
import wave

CHATTERBOX_LANGS = {"ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl", "no", "pl",
                    "pt", "ru", "sv", "sw", "tr", "zh"}
XTTS_LANGS = {"en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh-cn", "hu", "ko", "ja", "hi"}
# app language -> model language. Urdu is intentionally missing (no verified support; never substituted).
APP_LANG = {"en": "en", "hi": "hi", "roman_ur": "en"}
ENGINE_FACTS = {
    "chatterbox": {"license": "MIT", "commercial_use": True, "min_vram_gb": 6, "cpu_possible": True, "watermark": True},
    "xtts": {"license": "Coqui Public Model License (non-commercial)", "commercial_use": False, "min_vram_gb": 4,
             "cpu_possible": True, "watermark": False},
}


class CloneError(Exception):
    pass


def device() -> str:
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "none"


def probe() -> dict:
    engines, notes = [], []
    try:
        import chatterbox.mtl_tts  # noqa: F401
        engines.append("chatterbox")
    except Exception as e:  # noqa: BLE001
        notes.append(f"chatterbox: {e.__class__.__name__}")
    try:
        import TTS.api  # noqa: F401
        engines.append("xtts")
    except Exception as e:  # noqa: BLE001
        notes.append(f"xtts: {e.__class__.__name__}")
    return {"engines": engines, "device": device(), "detail": "ready" if engines else "; ".join(notes)}


def check_supported(engine: str, app_language: str) -> str:
    if app_language not in APP_LANG:
        raise CloneError("Voice cloning is not available for Urdu: neither Chatterbox Multilingual nor XTTS-v2 supports "
                         "Urdu. Options: a standard Urdu voice (MMS-TTS) or a Roman-Urdu lecture.")
    lang = APP_LANG[app_language]
    if engine == "chatterbox" and lang not in CHATTERBOX_LANGS:
        raise CloneError(f"Chatterbox does not support '{lang}'")
    if engine == "xtts" and lang not in XTTS_LANGS:
        raise CloneError(f"XTTS-v2 does not support '{lang}'")
    if engine not in ENGINE_FACTS:
        raise CloneError(f"Unknown cloning engine '{engine}'")
    return lang


def _write(path: str, samples, rate: int) -> float:
    import numpy as np
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    m = float(np.abs(x).max()) if x.size else 0.0
    if m > 1:
        x /= m
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return x.size / rate


class CloneSynth:
    """Callable synth(text, out_wav) -> seconds, speaking in the reference speaker's voice."""

    def __init__(self, engine: str, reference_wav: str, app_language: str, dev: str | None = None,
                 xtts_license_accepted: bool = False):
        self.engine = engine
        self.lang = check_supported(engine, app_language)
        self.reference = reference_wav
        self.dev = dev or device()
        if self.dev == "none":
            raise CloneError("PyTorch is not installed")
        if engine == "xtts":
            if not xtts_license_accepted:
                raise CloneError("XTTS-v2 is licensed for NON-COMMERCIAL use only (Coqui Public Model License). "
                                 "Accept the licence for this voice profile, or use Chatterbox (MIT).")
            os.environ["COQUI_TOS_AGREED"] = "1"
            from TTS.api import TTS
            self.model = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(self.dev)
            self.sr = 24000
        else:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS
            self.model = ChatterboxMultilingualTTS.from_pretrained(device=self.dev)
            self.sr = self.model.sr

    def _gen(self, text: str):
        if self.engine == "xtts":
            return self.model.tts(text=text, speaker_wav=self.reference, language=self.lang)
        wav = self.model.generate(text, language_id=self.lang, audio_prompt_path=self.reference)
        return wav.squeeze(0).detach().cpu().numpy()

    def __call__(self, text: str, out_wav: str) -> float:
        import re
        text = re.sub(r"\s+", " ", text).strip()
        if not re.search(r"[^\W\d_]", text):  # nothing speakable (e.g. "2.") -> a short pause, not a crash
            import numpy as np
            return _write(out_wav, np.zeros(int(self.sr * 0.3), dtype=np.float32), self.sr)
        try:
            wav = self._gen(text)
        except (IndexError, RuntimeError):
            # Chatterbox occasionally fails on very short or oddly punctuated input: retry once with
            # cleaned punctuation; a second failure is reported (no fake audio).
            clean = re.sub(r"[^\w\s,.?!'-]", " ", text, flags=re.UNICODE)
            clean = re.sub(r"\s+", " ", clean).strip().rstrip(".") + "."
            wav = self._gen(clean)
        return _write(out_wav, wav, self.sr)

    def unload(self):
        self.model = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass
