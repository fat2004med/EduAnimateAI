"""Per-language capability matrix and text preprocessing for narration.

The matrix is deliberately conservative: a capability is only marked "yes" when the
engine officially lists the language. Nothing here substitutes another language.
Sources (checked Dec 2026): XTTS-v2 model card (17 languages incl. Hindi, no Urdu; Coqui
Public Model License = non-commercial), Chatterbox Multilingual (MIT, 23 languages incl.
Hindi, no Urdu), Kokoro-82M (Apache-2.0, en-US/en-GB/Hindi/…, no cloning),
Meta MMS-TTS (CC-BY-NC-4.0, has urd-script_arabic, hin, eng), Piper voices (per-voice licences).
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

LANGUAGE_MATRIX = {
    "en": {
        "name": "English", "script": "Latin", "direction": "ltr",
        "text_generation": {"local": "yes — rule-based templates", "cloud": "yes — Qwen2.5 Instruct"},
        "tts": {"local": ["piper (en_US/en_GB voices)", "kokoro (en-us, en-gb)", "windows (built-in English voices)"],
                "cloud": ["mms-tts-eng", "kokoro"], "status": "supported"},
        "cloning": {"engines": ["chatterbox-multilingual (MIT)", "xtts-v2 (non-commercial CPML)"], "status": "supported"},
        "pronunciation": "good",
        "script_handling": "full",
        "voice_families": ["en"],
    },
    "hi": {
        "name": "Hindi", "script": "Devanagari", "direction": "ltr",
        "text_generation": {"local": "partial — connecting phrases only, source text kept", "cloud": "yes — Qwen2.5 (review output)"},
        "tts": {"local": ["kokoro (hf_alpha, hf_beta, hm_omega, hm_psi)", "piper hi_IN (if available)"],
                "cloud": ["mms-tts-hin", "kokoro"], "status": "supported"},
        "cloning": {"engines": ["chatterbox-multilingual (MIT)", "xtts-v2 (non-commercial CPML)"], "status": "supported"},
        "pronunciation": "fair to good (Kokoro Hindi voices are lightly trained)",
        "script_handling": "Devanagari font required; complex shaping needs libraqm for on-screen text",
        "voice_families": ["hi"],
    },
    "ur": {
        "name": "Urdu", "script": "Perso-Arabic (Nastaliq/Naskh)", "direction": "rtl",
        "text_generation": {"local": "partial — connecting phrases only, source text kept", "cloud": "experimental — Qwen2.5 Urdu output must be reviewed"},
        "tts": {"local": ["windows voice only if an Urdu (ur-PK) voice is installed"],
                "cloud": ["mms-tts-urd-script_arabic (CC-BY-NC-4.0, basic quality)"], "status": "cloud only"},
        "cloning": {"engines": [], "status": "not supported — no verified free cloning model lists Urdu"},
        "pronunciation": "basic (MMS); diacritics improve results",
        "script_handling": "RTL preserved in scripts and subtitles; on-screen video text needs libraqm + an Urdu font",
        "voice_families": ["ur"],
    },
    "roman_ur": {
        "name": "Roman Urdu", "script": "Latin (romanised Urdu)", "direction": "ltr",
        "text_generation": {"local": "partial — connecting phrases only", "cloud": "yes — Qwen2.5 (review output)"},
        "tts": {"local": ["English voices with Roman-Urdu pronunciation lexicon (approximate)"],
                "cloud": ["English voices with lexicon (approximate)"], "status": "approximate"},
        "cloning": {"engines": ["chatterbox / xtts in English mode reading Roman Urdu (approximate accent)"], "status": "approximate"},
        "pronunciation": "approximate — English accent; edit the lexicon to improve words",
        "script_handling": "full (Latin)",
        "voice_families": ["en"],
        "requires_acknowledgement": True,
    },
}

ROMAN_URDU_LEXICON = {
    "hai": "hay", "hain": "hayn", "mein": "mayn", "main": "mayn", "nahi": "nuh-hee", "nahin": "nuh-heen",
    "kya": "kyaa", "aap": "aap", "ye": "yay", "yeh": "yay", "wo": "voh", "woh": "voh", "ka": "kaa", "ki": "kee",
    "ke": "kay", "ko": "koh", "se": "say", "par": "pur", "aur": "owr", "bhi": "bhee", "tha": "thaa", "thi": "thee",
    "ho": "hoh", "ga": "gaa", "gi": "gee", "ge": "gay", "liye": "liyay", "sabaq": "subuk", "chaliye": "chaliyay",
    "samajhte": "sumujhtay", "karein": "karayn", "kar": "kur", "hota": "hotaa", "hoti": "hotee", "matlab": "mutlub",
    "tareef": "tareef", "misaal": "misaal", "qadam": "kudum", "jawab": "javaab", "sawal": "suvaal",
    "khulasa": "khulaasa", "aham": "uh-hum", "istemal": "istemaal", "hisaab": "hisaab", "farz": "farz",
    "dekhte": "daykhtay", "lagayen": "lagaayen", "kuch": "kuchh", "agar": "ugur", "lekin": "laykin",
    "jab": "jub", "tab": "tub", "sirf": "sirf", "bohat": "bohut", "bahut": "bohut", "zaroori": "zuroori",
}

_LEX_FILE: str | None = None


def set_lexicon_file(path: str | None) -> None:
    global _LEX_FILE
    _LEX_FILE = path


def roman_urdu_lexicon() -> dict:
    lex = dict(ROMAN_URDU_LEXICON)
    if _LEX_FILE and os.path.exists(_LEX_FILE):
        try:
            with open(_LEX_FILE, encoding="utf-8") as f:
                lex.update({k.lower(): v for k, v in json.load(f).items() if isinstance(v, str)})
        except (OSError, json.JSONDecodeError):
            pass
    return lex


def normalise_urdu(text: str) -> str:
    """Keep Urdu script; unify Arabic code points to Urdu ones and use Urdu punctuation."""
    t = unicodedata.normalize("NFC", text)
    t = t.replace("ـ", "")                       # tatweel
    for a, b in (("ي", "ی"), ("ى", "ی"), ("ك", "ک"), ("ە", "ہ")):
        t = t.replace(a, b)
    t = re.sub(r"(?<=[؀-ۿ])\s*\?", "؟", t)
    t = re.sub(r"(?<=[؀-ۿ])\s*,", "،", t)
    t = re.sub(r"(?<=[؀-ۿ])\s*\.(?=\s|$)", "۔", t)
    t = re.sub(r"(?<=[؀-ۿ]);", "؛", t)
    return re.sub(r"\s+", " ", t).strip()


def roman_urdu_for_tts(text: str) -> str:
    lex = roman_urdu_lexicon()

    def rep(m):
        w = m.group(0)
        r = lex.get(w.lower())
        if not r:
            return w
        return r.capitalize() if w[0].isupper() else r
    return re.sub(r"[A-Za-z]+", rep, text)


def prepare_tts_text(text: str, language: str) -> str:
    """Language-specific preprocessing of narration before speech synthesis."""
    from .tts import speakable
    if language == "ur":
        return normalise_urdu(text)
    if language == "hi":
        t = unicodedata.normalize("NFC", text).replace("|", "।")
        return re.sub(r"\s+", " ", t).strip()
    if language == "roman_ur":
        return roman_urdu_for_tts(speakable(text, "roman_ur"))
    return speakable(text, "en")


def split_for_tts(text: str, language: str, max_chars: int = 280) -> list[str]:
    """Sentence-level segments (keeps Urdu ۔ and Hindi । boundaries)."""
    parts = re.split(r"(?<=[.!?۔؟।])\s+", text.strip())
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > max_chars:
            cut = p.rfind(",", 0, max_chars)
            cut = cut if cut > 40 else p.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            out.append(p[: cut + 1].strip())
            p = p[cut + 1:].strip()
        if p:
            out.append(p)
    return _merge_tiny(out)


def _words(t: str) -> int:
    """Words that contain at least one letter (works for Latin, Urdu and Devanagari with vowel signs)."""
    return sum(1 for tok in t.split() if re.search(r"[^\W\d_]", tok))


def _merge_tiny(parts: list[str], min_words: int = 3) -> list[str]:
    """Attach pieces such as "2." or "Step 1:" to the following sentence: voice models (especially
    voice-cloning ones) fail or mumble on segments without real words."""
    merged: list[str] = []
    carry = ""
    for p in parts:
        p = (carry + " " + p).strip() if carry else p
        carry = ""
        if _words(p) < min_words:
            carry = p
            continue
        merged.append(p)
    if carry:
        if merged:
            merged[-1] = merged[-1] + " " + carry
        else:
            merged.append(carry)
    return merged


def check_voice_language(voice_family: str, language: str, acknowledged_approximation: bool = False) -> tuple[bool, str]:
    """Is a voice whose language family is `voice_family` acceptable for `language`? No silent substitution."""
    info = LANGUAGE_MATRIX.get(language)
    if not info:
        return False, f"Unknown language '{language}'"
    fam = (voice_family or "").lower()
    if fam in info["voice_families"]:
        if info.get("requires_acknowledgement") and not acknowledged_approximation:
            return False, ("Roman Urdu will be read by an English voice with a pronunciation lexicon. "
                           "Pronunciation is approximate — confirm to continue.")
        return True, ""
    return False, (f"This voice speaks '{fam or 'unknown'}', but the lecture language is {info['name']}. "
                   f"EduAnimate will not substitute another language. Supported options: "
                   f"{'; '.join(info['tts']['local'] + info['tts']['cloud'])}.")
