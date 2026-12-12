"""Build cloud/eduanimate_colab.ipynb and cloud/eduanimate_kaggle.ipynb.

Both notebooks embed the SAME eduanimate_core package (as a base64 ZIP), so the
cloud pipeline is identical to the local one. Re-run this script after changing
backend/eduanimate_core:   python scripts/build_notebooks.py
"""
import base64
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "backend" / "eduanimate_core"
OUT = ROOT / "cloud"


def core_b64() -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(CORE.glob("*.py")):
            z.write(f, f"eduanimate_core/{f.name}")
    return base64.b64encode(buf.getvalue()).decode()


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


CONFIG = '''
# ===== CONFIG — edit before running =====
CONFIG = {
    "use_llm": True,              # False = rule-based scripts only (fast, no model download)
    "model_id": "auto",           # "auto" picks by GPU/RAM, or e.g. "Qwen/Qwen2.5-1.5B-Instruct", "Qwen/Qwen2.5-3B-Instruct"
    "max_new_tokens": 1800,
    "regenerate_approved": False, # keep scripts you approved in the local app
    # Narration voice. "job" = what you chose in the app. Others:
    #   "auto"            personal voice if the job contains one, else Kokoro (en/hi) or MMS-TTS (Urdu)
    #   "kokoro:af_heart" Kokoro-82M standard voice (Apache-2.0; English/Hindi…; no Urdu)
    #   "mms"             Meta MMS-TTS standard voice (CC-BY-NC-4.0; English, Hindi, Urdu)
    #   "profile"         your consented personal voice (only if included in the job ZIP)
    #   "silent"          Silent Video Mode — NO speech (only if you really want that)
    "voice": "job",
    "clone_engine": "auto",       # "chatterbox" (MIT, 23 languages incl. en/hi) or "xtts" (non-commercial licence)
    "speed": None,                # None = speed chosen in the app
    "rerender_old_videos": True,  # re-render chapters made by an older version (narration is reused, NOT re-generated)
    "render": True,               # render chapter MP4s in the notebook
    "resolution": "720p",         # "720p" or "1080p"
    "aspect": "16:9",             # "16:9" or "9:16"
    "fps": 25,
    "supersample": 2,
    "theme": "whiteboard",        # whiteboard | chalkboard | modern
    "combine": True,              # join all chapters into final/lecture.mp4
}
'''

INSTALL_CORE = f'''
# Write the EduAnimate core engine (identical to the local app's backend/eduanimate_core)
import base64, io, zipfile, sys, os
CORE_ZIP = "{core_b64()}"
os.makedirs("/content/eduanimate" if os.path.exists("/content") else "eduanimate", exist_ok=True)
CORE_DIR = "/content/eduanimate" if os.path.exists("/content") else os.path.abspath("eduanimate")
if os.path.exists("/kaggle/working"):
    CORE_DIR = "/kaggle/working/eduanimate_code"
os.makedirs(CORE_DIR, exist_ok=True)
zipfile.ZipFile(io.BytesIO(base64.b64decode(CORE_ZIP))).extractall(CORE_DIR)
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
import importlib, eduanimate_core
importlib.reload(eduanimate_core)
print("EduAnimate core", eduanimate_core.__version__, "installed in", CORE_DIR)
'''

DEPS = '''
# Install lightweight dependencies (torch/transformers are pre-installed on Colab and Kaggle)
!pip -q install pymupdf python-docx python-pptx pydantic psutil pillow kokoro-onnx
import importlib.util, subprocess
if importlib.util.find_spec("transformers") is None:
    !pip -q install transformers accelerate sentencepiece
try:
    import torch
    if torch.cuda.is_available() and importlib.util.find_spec("bitsandbytes") is None:
        !pip -q install bitsandbytes   # enables 4-bit loading of larger models on GPU
except ImportError:
    print("PyTorch not available: AI script generation will fall back to rule-based mode.")
print(subprocess.run(["ffmpeg", "-hide_banner", "-version"], capture_output=True, text=True).stdout.splitlines()[0])
'''

HARDWARE = '''
# Hardware detection (CPU, RAM, GPU, GPU memory, disk) and model recommendation
from eduanimate_core.cloud_pipeline import detect_hardware, choose_model
import json
hw = detect_hardware(".")
print(json.dumps(hw, indent=2))
print("Suggested model:", choose_model(hw, CONFIG["model_id"]))
if not hw["gpu"]:
    print("No GPU detected: the pipeline still works on CPU (smaller model or rule-based scripts; rendering is CPU-based anyway).")
'''


CLONE_CELL = '''
# Install the voice-cloning engine ONLY if this job contains a consented personal voice profile
vp = info["manifest"].get("voice_profile")
wants_profile = CONFIG["voice"] in ("profile", "auto") or (CONFIG["voice"] == "job" and str(info["settings"].get("narration", {}).get("voice", "")).startswith("profile"))
if vp and wants_profile:
    eng = CONFIG["clone_engine"] if CONFIG["clone_engine"] != "auto" else vp.get("engine", "chatterbox")
    print("Voice profile:", vp["name"], "| language:", vp["language"], "| engine:", eng)
    if vp["language"] == "ur":
        print("Urdu voice cloning is not supported by Chatterbox or XTTS-v2.")
    elif eng == "xtts":
        if not vp.get("xtts_license_accepted"):
            print("XTTS-v2 is NON-COMMERCIAL (Coqui Public Model License) and was not accepted for this profile in the app. Use clone_engine='chatterbox'.")
        else:
            !pip -q install coqui-tts
    else:
        import importlib.util
        if importlib.util.find_spec("chatterbox") is None:
            !pip -q install chatterbox-tts
            # chatterbox-tts installs its own PyTorch version; torchvision no longer matches it, and the old
            # PyTorch is still loaded in this session -> remove torchvision and restart the session ONCE.
            !pip -q uninstall -y torchvision
            print("\n>>> Chatterbox installed. The session will now RESTART (a 'session crashed' message is expected).")
            print(">>> After it reconnects, run the cells again from the top, SKIPPING cell 2. This cell will not restart again.")
            import os, time
            time.sleep(2)
            os.kill(os.getpid(), 9)
        else:
            print("Chatterbox is installed and ready.")
else:
    print("No personal voice used in this run.")
'''

RUN = '''
# Run the pipeline. Safe to re-run: completed chapters are skipped (checkpoints in WORK_ROOT).
from eduanimate_core.cloud_pipeline import run_cloud_job
from eduanimate_core.voiceover import is_voiceover_job, run_voiceover_job
if is_voiceover_job(JOB_ZIP):   # Tutorial Voiceover job: only the script lines (+ consented voice sample)
    result_zip = run_voiceover_job(JOB_ZIP, WORK_ROOT, CONFIG)
else:
    result_zip = run_cloud_job(JOB_ZIP, WORK_ROOT, CONFIG)
print("\\nRESULT:", result_zip)
'''

COLAB = [
    md('''
# EduAnimate AI — Google Colab processing notebook

Processes a **job ZIP exported from the EduAnimate desktop app** (Rendering Center → Cloud tab) and produces a
**result ZIP** to import back into the app.

It also runs **Tutorial Voiceover jobs** (Tutorial Voiceover → "Export for Colab"): only the timestamped script lines
(and, with your permission, your consented voice sample) are uploaded; the screen recording stays on your laptop. The
result ZIP holds one audio clip per line — import it in the Tutorial Voiceover page and render the video there.

Pipeline: validate job → detect hardware → (optional) generate chapter scripts with a Qwen instruct model →
**real spoken narration** (Kokoro, MMS-TTS or your consented personal voice via Chatterbox/XTTS-v2) → animated scenes →
chapter MP4s → sentence-timed subtitles → combined lecture → result manifest → ZIP.
If the chosen voice cannot run (language, licence, memory), the notebook stops with an explanation — it never
switches language or produces a silent video unless you set `"voice": "silent"`.

* GPU is optional (Runtime → Change runtime type → T4 GPU). Without a GPU a small model or the rule-based generator is used.
* **Checkpoints:** mount Google Drive in step 4 so that a disconnected runtime can resume. Without Drive, a disconnect loses unsaved notebook state (your local project is never affected).
* Free notebook resources are not guaranteed; the pipeline unloads each model before the next stage to save memory.
'''),
    md("## 1. Configuration"), code(CONFIG),
    md("## 2. Install dependencies"), code(DEPS),
    md("## 3. Install the EduAnimate engine and check hardware"), code(INSTALL_CORE), code(HARDWARE),
    md("## 4. Checkpoint storage (recommended) and job upload"),
    code('''
# Mount Google Drive so checkpoints survive a disconnect (recommended). Set USE_DRIVE = False to skip.
USE_DRIVE = True
WORK_ROOT = "/content/eduanimate_work"
if USE_DRIVE:
    try:
        from google.colab import drive
        drive.mount("/content/drive")
        WORK_ROOT = "/content/drive/MyDrive/EduAnimate_checkpoints"
    except Exception as e:
        print("Drive not mounted:", e, "— checkpoints will be lost if the runtime disconnects.")
import os
os.makedirs(WORK_ROOT, exist_ok=True)
print("Work/checkpoint folder:", WORK_ROOT)
'''),
    code('''
# Upload the job ZIP exported by the EduAnimate app (…_job.zip)
import glob, os, shutil
from google.colab import files
USE_PREVIOUS_JOB = False   # True = reuse the newest job ZIP already in WORK_ROOT (resume without uploading again)
existing = sorted(glob.glob(os.path.join(WORK_ROOT, "*_job.zip")), key=os.path.getmtime)
if existing and USE_PREVIOUS_JOB:
    print("Reusing the newest job ZIP from a previous session:", existing[-1])
    JOB_ZIP = existing[-1]
else:
    print("Choose the job ZIP exported by the app (lecture …_job.zip or tutorial …_voiceover_job.zip).")
    print("Uploading the same ZIP again after a disconnect resumes from the checkpoints.")
    up = files.upload()
    name = [n for n in up if n.endswith(".zip")][0]
    JOB_ZIP = os.path.join(WORK_ROOT, os.path.basename(name))
    shutil.move(name, JOB_ZIP)
print("Using job:", JOB_ZIP)
'''),
    md("## 5. Validate the job manifest"),
    code('''
from eduanimate_core.packaging import load_job_package
from eduanimate_core.voiceover import is_voiceover_job, load_voiceover_job
if is_voiceover_job(JOB_ZIP):
    info = load_voiceover_job(JOB_ZIP, "/content/_job_check")
    m = info["manifest"]
    print("Tutorial voiceover:", m["tutorial_name"], "| voice:", m["voice"], "| lines:", len(m["lines"]))
    print("(The screen recording stays on your laptop; only these lines are voiced here.)")
    for ln in m["lines"][:50]:
        print(f"  {ln['time']:7.1f}s  {ln['text'][:90]}")
else:
    info = load_job_package(JOB_ZIP, "/content/_job_check")
    m = info["manifest"]
    print("Project:", m["project_name"], "| language:", m["language"], "| chapters:", len(m["chapters"]))
    for c in m["chapters"]:
        print(f"  - {c['chapter_id']}: {c['title']} (script: {c['script_status']})")
'''),
    md("## 5b. Personal voice (only if you included a consented voice profile)\n\nThe first time, this cell installs the voice engine and **restarts the session automatically**. Then run the cells again from the top, skipping cell 2."), code(CLONE_CELL),
    md("## 6. Run the pipeline (re-run this cell after a disconnect to resume)"), code(RUN),
    md("## 7. Download the result ZIP and import it in the app (Rendering Center → Cloud → Import)"),
    code('''
from google.colab import files
files.download(result_zip)
print("If the download does not start, find the file in", WORK_ROOT, "(Google Drive) and download it from there.")
'''),
]

KAGGLE = [
    md('''
# EduAnimate AI — Kaggle processing notebook

Same pipeline as the Colab notebook. **Before running:**
1. Add the job ZIP exported from the EduAnimate app as a Kaggle **Dataset** (Add Data → Upload).
2. Settings → **Internet: On** (needed to download the AI and TTS models).
3. Optional: Settings → Accelerator → GPU T4 or P100.

Checkpoints are written to `/kaggle/working/eduanimate_work`. When you **Save Version (Save & Run All)**, the output folder
is kept, so a later run can continue from it (attach the previous notebook output as input and copy it back — see step 4).
'''),
    md("## 1. Configuration"), code(CONFIG),
    md("## 2. Install dependencies"), code(DEPS),
    md("## 3. Install the EduAnimate engine and check hardware"), code(INSTALL_CORE), code(HARDWARE),
    md("## 4. Locate the job ZIP and checkpoint folder"),
    code('''
import glob, os, shutil
WORK_ROOT = "/kaggle/working/eduanimate_work"
os.makedirs(WORK_ROOT, exist_ok=True)
# Resume support: if a previous version's output is attached as input, copy its checkpoints back
for prev in glob.glob("/kaggle/input/*/eduanimate_work"):
    print("Restoring checkpoints from", prev)
    shutil.copytree(prev, WORK_ROOT, dirs_exist_ok=True)
jobs = sorted(glob.glob("/kaggle/input/**/*_job.zip", recursive=True), key=os.path.getmtime) or sorted(glob.glob(os.path.join(WORK_ROOT, "*_job.zip")), key=os.path.getmtime)
if not jobs:
    raise SystemExit("No *_job.zip found. Add the job ZIP exported by EduAnimate as a Kaggle dataset.")
JOB_ZIP = jobs[-1]
print("Using job:", JOB_ZIP)
'''),
    md("## 5. Validate the job manifest"),
    code('''
from eduanimate_core.packaging import load_job_package
from eduanimate_core.voiceover import is_voiceover_job, load_voiceover_job
if is_voiceover_job(JOB_ZIP):
    info = load_voiceover_job(JOB_ZIP, "/kaggle/working/_job_check")
    m = info["manifest"]
    print("Tutorial voiceover:", m["tutorial_name"], "| voice:", m["voice"], "| lines:", len(m["lines"]))
    print("(The screen recording stays on your laptop; only these lines are voiced here.)")
    for ln in m["lines"][:50]:
        print(f"  {ln['time']:7.1f}s  {ln['text'][:90]}")
else:
    info = load_job_package(JOB_ZIP, "/kaggle/working/_job_check")
    m = info["manifest"]
    print("Project:", m["project_name"], "| language:", m["language"], "| chapters:", len(m["chapters"]))
    for c in m["chapters"]:
        print(f"  - {c['chapter_id']}: {c['title']} (script: {c['script_status']})")
'''),
    md("## 5b. Personal voice (only if you included a consented voice profile)\n\nThe first time, this cell installs the voice engine and **restarts the session automatically**. Then run the cells again from the top, skipping cell 2."), code(CLONE_CELL),
    md("## 6. Run the pipeline (re-run to resume)"), code(RUN),
    md("## 7. Get the result"),
    code('''
import shutil
final = "/kaggle/working/" + os.path.basename(result_zip)
if os.path.abspath(result_zip) != final:
    shutil.copy(result_zip, final)
shutil.rmtree("/kaggle/working/_job_check", ignore_errors=True)
print("Download", final, "from the Output panel (right side) and import it in the EduAnimate app.")
'''),
]


def notebook(cells, kaggle=False):
    meta = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"}}
    if not kaggle:
        meta["accelerator"] = "GPU"
        meta["colab"] = {"provenance": []}
    return {"cells": cells, "metadata": meta, "nbformat": 4, "nbformat_minor": 5}


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    (OUT / "eduanimate_colab.ipynb").write_text(json.dumps(notebook(COLAB), indent=1), encoding="utf-8")
    (OUT / "eduanimate_kaggle.ipynb").write_text(json.dumps(notebook(KAGGLE, True), indent=1), encoding="utf-8")
    print("Notebooks written to", OUT)
