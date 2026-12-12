"""Cloud notebook pipeline (Google Colab / Kaggle).

run_cloud_job(job_zip, work_root, config) processes an exported EduAnimate job:
  validate -> (optional LLM) scripts -> narration -> scenes -> render -> subtitles
  -> combine -> result manifest -> result ZIP
with per-chapter checkpoints in `work_root/<job_id>/status.json` so that a
disconnected runtime can resume (if work_root is on persistent storage such as
Google Drive or /kaggle/working).
"""
from __future__ import annotations

import gc
import json
import os
import re
import shutil
import time
import traceback
import wave
from pathlib import Path
from typing import Callable

from .content import generate_chapter_script
from .packaging import FORMAT_VERSION, RESULT_FORMAT, load_job_package, write_result_package
from .pipeline import combine_lecture, narrate_chapter, render_chapter
from .script_schema import SECTION_KINDS, validate_script
from .utils import atomic_write_json, estimate_duration, read_json

DEFAULT_CONFIG = {
    "use_llm": True,
    "model_id": "auto",            # or e.g. "Qwen/Qwen2.5-1.5B-Instruct"
    "max_new_tokens": 1800,
    "regenerate_approved": False,  # keep scripts the user approved locally
    "voice": "job",                # job (as chosen in the app) | auto | mms | kokoro:<voice> | profile | silent
    "clone_engine": "auto",        # auto | chatterbox (MIT) | xtts (non-commercial licence)
    "speed": None,                 # None = value from the job
    "rerender_old_videos": True,   # re-render chapters made by an older version (reuses the existing narration)
    "render": True,
    "resolution": "720p", "aspect": "16:9", "fps": 25, "supersample": 2, "theme": "whiteboard",
    "combine": True,
}

MMS_MODELS = {"en": "facebook/mms-tts-eng", "roman_ur": "facebook/mms-tts-eng", "hi": "facebook/mms-tts-hin",
              "ur": "facebook/mms-tts-urd-script_arabic"}


# ------------------------------------------------------------------ hardware
def detect_hardware(path: str = ".") -> dict:
    info = {"cpu_count": os.cpu_count(), "gpu": False, "gpu_name": None, "gpu_mem_gb": 0.0}
    try:
        import psutil
        info["ram_gb"] = round(psutil.virtual_memory().total / 1e9, 1)
        info["ram_available_gb"] = round(psutil.virtual_memory().available / 1e9, 1)
    except ImportError:
        info["ram_gb"] = None
    try:
        info["disk_free_gb"] = round(shutil.disk_usage(path).free / 1e9, 1)
    except OSError:
        info["disk_free_gb"] = None
    try:
        import torch
        if torch.cuda.is_available():
            info["gpu"] = True
            info["gpu_name"] = torch.cuda.get_device_name(0)
            info["gpu_mem_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
    except Exception:  # noqa: BLE001
        pass
    return info


def choose_model(hw: dict, requested: str = "auto") -> dict:
    if requested and requested != "auto":
        return {"model_id": requested, "dtype": "auto", "quant4": False}
    try:
        import importlib.util
        has_bnb = importlib.util.find_spec("bitsandbytes") is not None
    except (ImportError, ValueError):
        has_bnb = False
    if hw.get("gpu"):
        mem = hw.get("gpu_mem_gb", 0)
        if mem >= 14 and has_bnb:
            return {"model_id": "Qwen/Qwen2.5-7B-Instruct", "dtype": "float16", "quant4": True}
        if mem >= 10:
            return {"model_id": "Qwen/Qwen2.5-3B-Instruct", "dtype": "float16", "quant4": False}
        if mem >= 5:
            return {"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "dtype": "float16", "quant4": False}
    ram = hw.get("ram_available_gb") or hw.get("ram_gb") or 0
    if ram >= 10:
        return {"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "dtype": "float32", "quant4": False}
    if ram >= 5:
        return {"model_id": "Qwen/Qwen2.5-0.5B-Instruct", "dtype": "float32", "quant4": False}
    return {"model_id": None, "dtype": None, "quant4": False}


class LLM:
    """Memory-aware loader around a Hugging Face causal LM. One model at a time."""

    def __init__(self, choice: dict, log: Callable[[str], None]):
        self.choice, self.log = choice, log
        self.model = self.tok = None

    def load(self) -> bool:
        mid = self.choice.get("model_id")
        if not mid:
            self.log("No suitable model for this hardware; using rule-based generation.")
            return False
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            kw = {}
            if self.choice.get("quant4"):
                from transformers import BitsAndBytesConfig
                kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16)
                kw["device_map"] = "auto"
            elif torch.cuda.is_available():
                kw["torch_dtype"] = torch.float16
                kw["device_map"] = "auto"
            else:
                kw["torch_dtype"] = torch.float32
            self.log(f"Loading model {mid} ...")
            self.tok = AutoTokenizer.from_pretrained(mid)
            self.model = AutoModelForCausalLM.from_pretrained(mid, low_cpu_mem_usage=True, **kw)
            self.model.eval()
            self.log("Model loaded.")
            return True
        except Exception as e:  # noqa: BLE001
            self.log(f"Could not load model {mid}: {e}. Falling back to rule-based generation.")
            self.unload()
            return False

    def generate(self, system: str, user: str, max_new_tokens: int) -> str:
        import torch
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        text = self.tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        inputs = self.tok([text], return_tensors="pt").to(self.model.device)
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, repetition_penalty=1.05)
        return self.tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)

    def unload(self):
        self.model = self.tok = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass


SYSTEM_PROMPT = (
    "You are an expert, patient teacher who explains material to beginners. You write narration for an animated "
    "video lecture. Use ONLY facts from the provided source text; when you add an explanation, example or analogy that "
    "is not in the source, set origin to \"supplementary\". Explain every symbol in every formula, why and when a "
    "formula is used, and do not skip steps. Reply with a JSON array only, no prose."
)

_LANG_NAMES = {"en": "English", "ur": "Urdu (Urdu script)", "roman_ur": "Roman Urdu (Urdu written in Latin letters)", "hi": "Hindi"}


def _chapter_text(blocks: list[dict], limit: int = 6000) -> str:
    lines = []
    for b in blocks:
        ref = b.get("ref", {})
        loc = f"p{ref['page']}" if ref.get("page") else (f"s{ref['slide']}" if ref.get("slide") else "")
        lines.append(f"[{loc}] {b.get('text', '')}")
    t = "\n".join(lines)
    return t[:limit]


def _parse_json_array(text: str) -> list:
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise ValueError("no JSON array in model output")
    return json.loads(m.group(0))


def llm_chapter_script(llm: LLM, project_id: str, chapter: dict, language: str, cfg: dict,
                       log: Callable[[str], None]) -> dict:
    """Chunk-based generation: one call per ~3000-char chunk for explanations, then one call for the
    intro/objectives/summary/questions. Each call is validated; failures raise ValueError."""
    blocks = chapter.get("blocks", [])
    chunks, cur, size = [], [], 0
    for b in blocks:
        if cur and size + len(b.get("text", "")) > 3000:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(b)
        size += len(b.get("text", ""))
    if cur:
        chunks.append(cur)
    lang = _LANG_NAMES.get(language, "English")
    sections: list[dict] = []
    schema_hint = ('Each item: {"kind": one of ' + json.dumps(SECTION_KINDS) + ', "title": str, "narration": str (spoken, '
                   f'in {lang}), "on_screen_text": [max 6 short bullet strings], "template": one of ["bullets","definition",'
                   '"formula","worked_example","flowchart","classroom","summary","quiz","neural_network","array"], '
                   '"formula": optional str, "symbols": optional [{"symbol": str, "meaning": str}], '
                   '"steps": optional [str], "pages": [int], "origin": "source"|"supplementary"|"mixed"}')
    plan = [("detail", c) for c in chunks] + [("frame", blocks)]
    for kind, chunk in plan:
        src = _chapter_text(chunk)
        if kind == "detail":
            task = ("Write 3-8 sections covering this part of the chapter in order: basic explanation, detailed "
                    "explanation, important terms and definitions, every formula (with symbol meanings and a worked "
                    "example with numbers), practical examples and step-by-step derivations where applicable.")
        else:
            task = ("Write these sections for the whole chapter: introduction, objectives, prerequisites, "
                    "common_mistakes, summary, revision_questions (5 questions with short answers in narration).")
        user = f"Chapter: {chapter['title']}\nLanguage: {lang}\n{task}\n{schema_hint}\n\nSOURCE:\n{src}"
        last_err = None
        for attempt in range(2):
            try:
                raw = llm.generate(SYSTEM_PROMPT, user, cfg.get("max_new_tokens", 1800))
                items = _parse_json_array(raw)
                if not items:
                    raise ValueError("empty array")
                sections.append(("frame" if kind == "frame" else "detail", items, chunk))
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                log(f"  model output not valid JSON (attempt {attempt + 1}): {e}")
        else:
            raise ValueError(f"model failed to produce valid sections: {last_err}")
    frame = [s for s in sections if s[0] == "frame"]
    detail = [s for s in sections if s[0] == "detail"]
    order_front = ["introduction", "objectives", "prerequisites"]
    front, back = [], []
    for _, items, chunk in frame:
        for it in items:
            (front if it.get("kind") in order_front else back).append((it, chunk))
    middle = [(it, chunk) for _, items, chunk in detail for it in items]
    out_secs = []
    cid = chapter["chapter_id"]
    doc_name = next((b["ref"].get("document") for b in blocks if b.get("ref")), "source")
    for i, (it, chunk) in enumerate(front + middle + back):
        narration = str(it.get("narration", "")).strip()
        if not narration:
            continue
        tpl = it.get("template", "bullets")
        params: dict = {}
        fd = None
        if it.get("formula"):
            from .formula import analyse_formula
            fd = analyse_formula(str(it["formula"]), narration)
            if it.get("symbols"):
                fd["symbols"] = [{"symbol": s.get("symbol", ""), "meaning": s.get("meaning", ""), "from_source": False}
                                 for s in it["symbols"] if isinstance(s, dict)]
            params = {"expression": fd["expression"], "symbols": fd.get("symbols", [])}
            if tpl not in ("formula", "worked_example"):
                tpl = "formula"
        if it.get("steps"):
            params["steps"] = [str(x)[:80] for x in it["steps"]][:6]
        if tpl == "definition":
            ost = it.get("on_screen_text") or []
            params.update({"term": it.get("title", ""), "definition": (ost[-1] if ost else narration)[:200]})
        if tpl == "quiz":
            params["questions"] = [str(x) for x in (it.get("on_screen_text") or [])][:5]
        if tpl == "classroom":
            params.update({"speech": str(it.get("title", ""))[:60], "board": str(it.get("title", ""))[:60]})
        pages = [p for p in (it.get("pages") or []) if isinstance(p, int)]
        refs = [{"document": doc_name, "page": p} for p in pages] or [b["ref"] for b in chunk[:3] if b.get("ref")]
        sec = {"section_id": f"{cid}_s{len(out_secs) + 1:02d}", "kind": it.get("kind", "custom"), "title": str(it.get("title", ""))[:120],
               "narration": narration, "on_screen_text": [str(x) for x in (it.get("on_screen_text") or [])][:7],
               "animation_instructions": {"template": tpl, "params": params}, "source_references": refs,
               "estimated_duration": estimate_duration(narration), "origin": it.get("origin", "mixed")
               if it.get("origin") in ("source", "supplementary", "mixed") else "mixed",
               "needs_review": False, "scene_description": f"{tpl} scene"}
        if fd:
            sec["formula_data"] = fd
        out_secs.append(sec)
    script = {"project_id": project_id, "chapter_id": cid, "chapter_title": chapter["title"], "language": language,
              "generator": f"cloud-llm:{llm.choice.get('model_id')}", "status": "draft", "sections": out_secs,
              "notes": ["Generated by an AI model in the cloud notebook. Review before publishing."]}
    return validate_script(script)


# ------------------------------------------------------------------ TTS (cloud)
class MMSVoice:
    """Meta MMS-TTS via transformers (CC-BY-NC 4.0 licence; free for non-commercial education)."""

    def __init__(self, language: str, log):
        from transformers import AutoTokenizer, VitsModel
        mid = MMS_MODELS.get(language, MMS_MODELS["en"])
        log(f"Loading MMS-TTS model {mid} ...")
        self.tok = AutoTokenizer.from_pretrained(mid)
        self.model = VitsModel.from_pretrained(mid)
        self.rate = self.model.config.sampling_rate

    def __call__(self, text: str, out_wav: str) -> float:
        import numpy as np
        import torch
        from .utils import split_sentences
        pieces = split_sentences(text) or [text]
        audio = []
        silence = np.zeros(int(self.rate * 0.3), dtype=np.float32)
        for p in pieces:
            inputs = self.tok(p, return_tensors="pt")
            if inputs["input_ids"].shape[1] == 0:
                continue
            with torch.no_grad():
                wav = self.model(**inputs).waveform[0].cpu().numpy().astype(np.float32)
            audio += [wav, silence]
        data = np.concatenate(audio) if audio else silence
        data = np.clip(data / max(1e-6, float(np.abs(data).max())) * 0.9, -1, 1)
        with wave.open(out_wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes((data * 32767).astype(np.int16).tobytes())
        return len(data) / self.rate

    def unload(self):
        self.model = self.tok = None
        gc.collect()


# ------------------------------------------------------------------ voice adapter
class VoiceSelectionError(Exception):
    pass


def _alternatives(language: str) -> str:
    from .languages import LANGUAGE_MATRIX
    info = LANGUAGE_MATRIX.get(language, {})
    return "Alternatives for {}: {}".format(info.get("name", language), "; ".join(info.get("tts", {}).get("cloud", [])) or "none")


def select_voice(cfg: dict, job: dict, language: str, hw: dict, log, work_root) -> tuple[str, Callable | None, Callable | None]:
    """Pick a narration engine from configuration, language, hardware and licences.
    Returns (name, synth(text, out)->seconds, unload). Never substitutes another language."""
    from .languages import check_voice_language
    requested = cfg.get("voice", "job")
    if requested == "job":
        requested = (job["settings"].get("narration") or {}).get("voice") or "auto"
    profile_meta = job["manifest"].get("voice_profile")
    if requested == "auto":
        if profile_meta:
            requested = "profile"
        elif language == "ur":
            requested = "mms"
        else:
            requested = "kokoro:" + ("hf_alpha" if language == "hi" else "af_heart")
    if requested == "silent":
        return "silent", None, None
    if requested.startswith("profile"):
        if not profile_meta:
            raise VoiceSelectionError("A personal voice was requested but the job contains no voice profile (it is only "
                                      "included when you explicitly allow it in the app). " + _alternatives(language))
        from .clone_engines import APP_LANG, CloneError, CloneSynth
        if language not in APP_LANG:
            raise VoiceSelectionError("Voice cloning is not supported for Urdu by any verified free model. " + _alternatives(language))
        engine = cfg.get("clone_engine", "auto")
        if engine == "auto":
            engine = profile_meta.get("engine") or "chatterbox"
        ref = os.path.join(job["dir"], "voice_profiles", profile_meta["id"], "sample.wav")
        if not os.path.exists(ref):
            raise VoiceSelectionError("Voice profile sample missing from the job package")
        if not hw.get("gpu"):
            log("No GPU: voice cloning will run on the CPU (slow). Switch the runtime to a GPU for long lectures.")
        try:
            synth = CloneSynth(engine, ref, language, xtts_license_accepted=bool(profile_meta.get("xtts_license_accepted")))
        except CloneError as e:
            raise VoiceSelectionError(f"{e} " + _alternatives(language)) from e
        except Exception as e:  # noqa: BLE001  (out of memory, missing package, download failure)
            other = "xtts" if engine == "chatterbox" else "chatterbox"
            raise VoiceSelectionError(f"Could not load the {engine} cloning model on {'GPU' if hw.get('gpu') else 'CPU'} "
                                      f"(RAM {hw.get('ram_available_gb')} GB, VRAM {hw.get('gpu_mem_gb')} GB): {e}. Try: a GPU runtime, "
                                      f"CONFIG['clone_engine'] = '{other}', or a standard voice. " + _alternatives(language)) from e
        log(f"Personal voice '{profile_meta['name']}' with {engine} on {synth.dev}")
        return f"profile:{profile_meta['id']}({engine})", synth, synth.unload
    if requested == "mms":
        if language == "roman_ur":
            log("Roman Urdu is read with the English MMS voice (approximate pronunciation).")
        try:
            v = MMSVoice(language, log)
        except Exception as e:  # noqa: BLE001
            raise VoiceSelectionError(f"MMS-TTS could not be loaded: {e}. " + _alternatives(language)) from e
        return f"mms:{MMS_MODELS[language]}", v, v.unload
    if requested.startswith("kokoro:"):
        from .voice_engines import KOKORO_LANG, Kokoro
        name = requested.split(":", 1)[1]
        fam = KOKORO_LANG.get(name[:1], ("", "?"))[1]
        ok, msg = check_voice_language(fam, language, acknowledged_approximation=True)
        if not ok:
            raise VoiceSelectionError(msg)
        vdir = os.path.join(str(work_root), "voices")
        try:
            Kokoro.install(vdir)
            Kokoro.load(vdir)
        except Exception as e:  # noqa: BLE001
            raise VoiceSelectionError(f"Kokoro could not be prepared: {e}. " + _alternatives(language)) from e
        speed = float(cfg.get("speed") or (job["settings"].get("narration") or {}).get("speed") or 1.0)
        return requested, (lambda t, o: Kokoro.synth(vdir, name, t, o, speed)), None
    raise VoiceSelectionError(f"Voice '{requested}' cannot be used in the cloud notebook. Use auto, mms, kokoro:<voice>, "
                              "profile or silent.")


# ------------------------------------------------------------------ main
def run_cloud_job(job_zip: str, work_root: str, config: dict | None = None,
                  log: Callable[[str], None] = print) -> str:
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    t_start = time.time()
    work_root = Path(work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    extract_dir = work_root / "_job_extract"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    job = load_job_package(job_zip, str(extract_dir))
    man = job["manifest"]
    job_dir = work_root / man["job_id"]
    job_dir.mkdir(parents=True, exist_ok=True)
    log_lines: list[str] = []

    def L(msg: str):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        log_lines.append(line)
        log(line)
        (job_dir / "logs").mkdir(exist_ok=True)
        with open(job_dir / "logs" / "pipeline_log.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    status_path = job_dir / "status.json"
    status = read_json(status_path, {}) or {}
    status.setdefault("chapters", {})
    L(f"Job {man['job_id']} for project '{man.get('project_name')}' ({len(man['chapters'])} chapters)")
    if status["chapters"]:
        done = [c for c, s in status["chapters"].items() if s.get("stage") == "completed"]
        L(f"Resuming from checkpoint: {len(done)} chapter(s) already completed")
    hw = detect_hardware(str(work_root))
    L(f"Hardware: {json.dumps(hw)}")
    language = man.get("language", "en")
    project_id = man["project_id"]
    chapters = sorted(job["content"]["chapters"], key=lambda c: c["order"])
    render_settings = {k: cfg[k] for k in ("resolution", "aspect", "fps", "supersample", "theme")}
    render_settings["title_card"] = True

    # ---- 1. scripts (LLM loaded once, unloaded before TTS/rendering)
    scripts_dir = job_dir / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    need_gen = []
    for ch in chapters:
        cid = ch["chapter_id"]
        if (scripts_dir / f"{cid}.json").exists():
            continue
        existing = job["scripts"].get(cid)
        if existing and existing.get("status") == "approved" and not cfg["regenerate_approved"]:
            atomic_write_json(scripts_dir / f"{cid}.json", existing)
            L(f"{cid}: keeping script approved by the user")
        else:
            need_gen.append(ch)
    llm = None
    if need_gen and cfg["use_llm"]:
        choice = choose_model(hw, cfg["model_id"])
        L(f"Model selection: {choice}")
        llm = LLM(choice, L)
        if not llm.load():
            llm = None
    prev_titles: list[str] = []
    for ch in chapters:
        cid = ch["chapter_id"]
        if ch in need_gen:
            script = None
            if llm:
                try:
                    L(f"{cid}: generating script with {llm.choice['model_id']} ...")
                    script = llm_chapter_script(llm, project_id, ch, language, cfg, L)
                except Exception as e:  # noqa: BLE001
                    L(f"{cid}: AI generation failed ({e}); using rule-based generator for this chapter")
            if script is None:
                existing = job["scripts"].get(cid)
                script = existing or validate_script(generate_chapter_script(project_id, ch, cid, language, prev_titles))
            atomic_write_json(scripts_dir / f"{cid}.json", script)
        status["chapters"].setdefault(cid, {})["script"] = "completed"
        atomic_write_json(status_path, status)
        prev_titles.append(ch["title"])
    if llm:
        llm.unload()
        L("Model unloaded")

    # ---- 2. narration (real speech required; Silent mode only when explicitly configured)
    try:
        voice_name, synth, unload = select_voice(cfg, job, language, hw, L, work_root)
    except VoiceSelectionError as e:
        L(f"NARRATION NOT POSSIBLE: {e}")
        raise
    nsettings = (job["settings"].get("narration") or {})
    speed = float(cfg.get("speed") or nsettings.get("speed") or 1.0)
    silent = voice_name == "silent"
    L(f"Narration engine: {voice_name}" + (" — SILENT VIDEO MODE (explicitly configured)" if silent else ""))
    render_settings["silent_mode"] = silent
    results = []
    for ch in chapters:
        cid = ch["chapter_id"]
        st = status["chapters"].setdefault(cid, {})
        script = read_json(scripts_dir / f"{cid}.json")
        try:
            from .pipeline import RENDER_VERSION
            done_rec = read_json(job_dir / "videos" / f"{cid}.json", {}) or {}
            if st.get("stage") == "completed" and (job_dir / "videos" / f"{cid}.mp4").exists():
                if done_rec.get("render_version") == RENDER_VERSION or not cfg.get("rerender_old_videos", True):
                    L(f"{cid}: already completed (checkpoint)")
                    results.append(done_rec)
                    continue
                L(f"{cid}: re-rendering with the improved animations (narration is reused, not regenerated)")
            L(f"{cid}: narration ...")
            narrate_chapter(script, str(job_dir), None, language, speed=speed, silent_mode=silent,
                            synth=None if silent else synth, synth_name=voice_name)
            st["stage"] = "narrated"
            atomic_write_json(status_path, status)
            if cfg["render"]:
                L(f"{cid}: rendering ...")
                res = render_chapter(script, str(job_dir), render_settings, log=L)
                results.append(res)
            st["stage"] = "completed"
            st.pop("error", None)
        except Exception as e:  # noqa: BLE001
            st["stage"] = "failed"
            st["error"] = str(e)
            L(f"{cid}: FAILED — {e}\n{traceback.format_exc(limit=3)}")
        atomic_write_json(status_path, status)
    if unload:
        unload()

    final = None
    completed = [r for r in results if r]
    if cfg["render"] and cfg["combine"] and completed and len(completed) == len(chapters):
        try:
            L("Combining chapters into the final lecture ...")
            f = combine_lecture(completed, str(job_dir))
            final = {"video": "final/lecture.mp4", "subtitles": "final/lecture.srt", "duration": f["duration"]}
        except Exception as e:  # noqa: BLE001
            L(f"Combining failed: {e}. Chapter videos are still included.")
    elif cfg["render"] and len(completed) != len(chapters):
        L("Not all chapters completed; final video not combined. Re-run this notebook to retry failed chapters.")

    # ---- 3. result manifest + ZIP
    man_chapters = []
    for ch in chapters:
        cid = ch["chapter_id"]
        st = status["chapters"].get(cid, {})
        entry = {"chapter_id": cid, "title": ch["title"], "status": "completed" if st.get("stage") == "completed" else
                 ("failed" if st.get("stage") == "failed" else "partial"), "script": f"scripts/{cid}.json"}
        if st.get("error"):
            entry["error"] = st["error"][:500]
        # one combined narration WAV per chapter (convenient for the local app's Voice Studio)
        narr = read_json(job_dir / "audio" / cid / "narration.json", {}) or {}
        script = read_json(scripts_dir / f"{cid}.json")
        wavs = [narr[s["section_id"]]["path"] for s in script["sections"] if s["section_id"] in narr and os.path.exists(narr[s["section_id"]]["path"])]
        if wavs and len(wavs) == len(script["sections"]):
            from .video import build_padded_audio
            from .tts import wav_duration
            out_wav = job_dir / "audio" / f"{cid}.wav"
            build_padded_audio([(w, wav_duration(w) + 0.3) for w in wavs], str(out_wav))
            entry["audio"] = f"audio/{cid}.wav"
        if (job_dir / "videos" / f"{cid}.mp4").exists() and entry["status"] == "completed":
            entry["video"] = f"videos/{cid}.mp4"
            entry["subtitles"] = f"subtitles/{cid}.srt"
            entry["scenes"] = f"scenes/{cid}.json"
            vj = read_json(job_dir / "videos" / f"{cid}.json", {}) or {}
            entry["duration"] = vj.get("duration")
        man_chapters.append(entry)
    result_manifest = {
        "format": RESULT_FORMAT, "format_version": FORMAT_VERSION, "job_id": man["job_id"], "project_id": project_id,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "generator": {"llm": (llm.choice.get("model_id") if llm else "rule-based"), "tts": voice_name, "hardware": hw,
                      "settings": render_settings, "runtime_seconds": round(time.time() - t_start)},
        "chapters": man_chapters, "final": final, "log": "logs/pipeline_log.txt",
    }
    atomic_write_json(job_dir / "result_manifest.json", result_manifest)
    out_zip = work_root / f"{man['job_id']}_result.zip"
    write_result_package(str(job_dir), str(out_zip), result_manifest)
    L(f"Result package written: {out_zip} ({out_zip.stat().st_size / 1e6:.1f} MB)")
    return str(out_zip)
