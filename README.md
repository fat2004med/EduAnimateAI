# EduAnimate AI

**Local-first educational document → narrated, animated video lecture generator.**

## Demo video

[![EduAnimate AI demo video (3 min)](docs/demo_thumbnail.jpg)](https://github.com/fat2004med/EduAnimateAI/releases/download/v1.0/EduAnimate_AI_tutorial.mp4)

**[▶ Watch the 3-minute demo (MP4, 1080p)](https://github.com/fat2004med/EduAnimateAI/releases/download/v1.0/EduAnimate_AI_tutorial.mp4)** ·
[English subtitles (SRT)](https://github.com/fat2004med/EduAnimateAI/releases/download/v1.0/EduAnimate_AI_tutorial.srt) ·
[Release v1.0](https://github.com/fat2004med/EduAnimateAI/releases/tag/v1.0)

How it works in five steps: **Upload** a document → **check** the chapters → **approve** the lecture scripts →
generate the **voice** → **render** the animated MP4. The demo walks through every page of the app and ends with a
lecture that EduAnimate produced on its own. Narration: an AI clone of the author's own voice (ElevenLabs), used with
her consent.

Upload a PDF, DOCX, PPTX or TXT file. EduAnimate extracts the text (with page/slide references), organises it into
chapters, writes a beginner-friendly chapter-wise lecture script, narrates it with a local Piper voice, builds animated
whiteboard / motion-graphics / cartoon / technical scenes, and renders an H.264 MP4 with SRT subtitles — on an ordinary
Windows laptop with integrated graphics. Heavier AI work (LLM-written scripts, Urdu/Hindi neural narration, large
renders) can optionally be done in free **Google Colab** or **Kaggle** notebooks through ZIP export/import.

Built and tuned for: Dell Latitude 5290 · Windows 10 Pro 64-bit · Intel Core i5-8250U · 8 GB RAM · Intel UHD 620 ·
20 GB free on C: and 25 GB free on D:.

**Not required:** NVIDIA GPU, CUDA, Ollama, local LLMs, PyTorch on the laptop, Docker, WSL, paid APIs or subscriptions.

---

## 1. Install (one time)

You need three free tools. Install them first, then run `setup.bat`.

| Tool | Why | How |
|---|---|---|
| **Python 3.11 or 3.12 (64-bit)** | backend | <https://www.python.org/downloads/windows/> → tick **"Add python.exe to PATH"** |
| **Node.js LTS** *(optional)* | only needed to rebuild the UI — a pre-built UI is included | <https://nodejs.org/> (LTS installer) |
| **FFmpeg** | creates the MP4 files | `winget install Gyan.FFmpeg` in a terminal, **or** download the "release essentials" ZIP from <https://www.gyan.dev/ffmpeg/builds/> and copy its `bin` folder to `EduAnimateAI\tools\ffmpeg\bin\` |
| Tesseract OCR *(optional)* | only for scanned PDFs | <https://github.com/UB-Mannheim/tesseract/wiki> |

Then:

1. Copy/unzip the `EduAnimateAI` folder somewhere, e.g. `D:\Apps\EduAnimateAI` (any drive works).
2. Double-click **`setup.bat`**. It will:
   1. check Python, 2. check Node.js, 3. check FFmpeg,
   4. create a virtual environment in `.venv`,
   5. install only the lightweight packages from `requirements-local.txt` (+ `piper-tts` and `kokoro-onnx` for narration),
   6. ask for the data folder (default **`D:\EduAnimateAI`**) and create the folders + SQLite database,
   7. build the React interface (`npm install` + `npm run build`) if Node.js is installed, otherwise use the included pre-built UI,
   8. show free disk space, RAM, CPU, GPU and tool status,
   9. list anything still missing.

   Disk use after setup: about 350–450 MB for `.venv` + `frontend\node_modules`. No AI models are downloaded.
3. Run **`check_system.bat`** at any time to see the compatibility report.

## 2. Run

* **`start.bat`** — starts the FastAPI backend (minimised window "EduAnimate Backend"), waits until it answers, and opens
  <http://127.0.0.1:8000> in your browser. The built React UI is served by the backend, so only one process runs
  (lower RAM use).
* **`start.bat dev`** — additionally starts the Vite dev server on <http://localhost:5173> (for UI development).
* **`stop.bat`** — stops the backend (and the dev server). Unfinished jobs are marked *interrupted* and can be resumed.

Everything works offline once installed (voice downloads and the cloud notebooks need internet).

## 3. Using the app

| Page | What it does |
|---|---|
| **Dashboard** | totals (projects, completed / processing lectures, documents), free storage, processing mode, recent projects, interrupted-work alerts |
| **New Lecture** | create a project (English, Urdu, Roman Urdu, Hindi), drag-and-drop documents, optional OCR |
| **Document Library** | all documents, status, pages not extracted, remove (original file kept unless you tick delete) |
| **Document Analysis** | every extracted block with type (heading/paragraph/list/formula/table) and page/slide reference; failed pages listed; detect, rename, reorder, merge or delete chapters |
| **Lecture Script Editor** | generate scripts, edit narration and on-screen text, choose the visual template per section, simplify wording, add worked examples, reorder/duplicate/remove sections, live duration estimate, source references, *From source / Supplementary* labels, JSON view, **Approve** |
| **Voice Studio** | Piper status, voice catalogue with **size and licence shown before download**, preview, speed, language check, narration per chapter (or a silent track), per-section audio players |
| **Animation Studio** | animated SVG preview of every scene, 16:9 or 9:16, whiteboard / chalkboard / modern themes, change a section's template |
| **Rendering Center** | resolution (720p/1080p), aspect, FPS, smoothing, title cards; disk/time estimate and low-space warning; chapter-wise render with progress, logs, **cancel / resume**; **Cloud tab** for job export and result import |
| **Video Library** | final lecture and chapter MP4s that really exist on disk, player with subtitles, MP4/SRT download, copy to output folder |
| **Project History** | all projects, backup (documents + extracted text + scripts), delete with name confirmation, activity log |
| **Settings** | language, speaking rate, upload limit, OCR, video defaults, storage thresholds, output folder, temp cleanup, FFmpeg/Piper/font paths, **system check** |
| **Help & Tutorials** | step-by-step guide, cloud workflow, FAQ |

### Typical workflow
New Lecture → upload → Document Analysis (check chapters) → Script Editor (**Generate all**, edit, **Approve**) →
Voice Studio (install Kokoro or a Piper voice once, preview, **Generate narration**) → Animation Studio (preview) → Rendering Center
(**Start render**) → Video Library.

### What the local script generator does (and does not do)
Local mode uses **no language model**. For each chapter it builds: introduction, learning objectives, prerequisites,
basic explanation (source sentences, simplified), key terms, definitions (detected from the text), detailed explanation
(the source paragraphs, preserved), every formula with each symbol's meaning **taken from the source** (missing
meanings are flagged *needs review*, never invented), a worked example computed with a safe arithmetic evaluator,
step-by-step procedures, practical examples from the source, common mistakes (generic study guidance), summary and
revision questions with answers. Anything not from your document is labelled **Supplementary**; source sections carry
page/slide references. Connecting phrases are available in English, Roman Urdu, Urdu and Hindi; the source text itself
is not translated in local mode. For AI-written explanations, derivations and full translation use the cloud notebooks.

## 4. Narration and voices (real speech is required)

A narrated lecture **must** have real speech. Rendering refuses chapters without generated narration, and every
narrated section is checked for audible speech (a silent or failed engine stops the job with an error). A video
without speech is only produced when you explicitly tick **Silent Video Mode** (Voice Studio and Rendering Center).

**Standard voices (local, free):**

| Engine | Runs | Download | Languages | Licence |
|---|---|---|---|---|
| **Kokoro-82M** (recommended) | laptop CPU (ONNX) | ≈120 MB once | US/UK English, Hindi (+ es, fr, it, pt, ja, zh); no Urdu | weights Apache-2.0; espeak-ng GPL-3.0 |
| **Piper** | laptop CPU (fastest) | ≈60 MB per voice | English voices; Hindi voices may exist; no Urdu | per voice (MODEL_CARD) |
| **Windows voices** | built into Windows | none | whatever Windows has installed | part of Windows |

Voice Studio shows each engine's status, size and licence before download, lets you preview every voice, choose the
speaking speed and the pause between sentences, and regenerate single chapters. Narration is generated sentence by
sentence: each section's scene lasts exactly as long as its speech (plus the section pause from Settings), and
subtitles use the real start/end time of every sentence. The *Audio library* tab lists all generated audio and can
merge a chapter into one WAV.

Speed measured while developing (2-core cloud CPU): Piper ≈2× faster than real time, Kokoro ≈0.6× real time. On the
i5-8250U expect roughly double that. For a 60-minute lecture Piper takes ~15–30 min, Kokoro ~45–90 min — or use the
cloud notebook.

**Personal voice profiles (optional voice cloning, consent required).** Create a profile from your own voice (or a
voice you have explicit permission to use): record in the browser or upload WAV/MP3/M4A, see duration, noise floor,
signal-to-noise, clipping and a quality score, and confirm the consent statement. The sample is converted to WAV,
stored only in `Voices\profiles\<id>` (Windows access limited to your user), never exported unless you allow it for
that profile *and* confirm at export, and can be replaced or securely deleted at any time. Every consent, export,
replacement and deletion is written to `Voices\consent_log.jsonl` (without audio).

| Cloning model | Licence | Languages | Needs |
|---|---|---|---|
| **Chatterbox Multilingual** (default) | MIT (commercial use OK; adds an inaudible watermark) | 23 incl. English, Hindi — **no Urdu** | GPU recommended; CPU works, slowly |
| **XTTS-v2** (coqui-tts fork) | Coqui Public Model License — **non-commercial only**, must be accepted per profile | 17 incl. English, Hindi — **no Urdu** | ≈2 GB model; GPU recommended |

Where cloned narration is generated:
* **Cloud notebook (recommended):** export a job with *My personal voice* selected; the notebook installs the chosen
  engine and narrates on the free GPU (CPU fallback with a warning).
* **On the laptop (optional):** run `install_voice_cloning.bat`. It creates a separate `.venv-voice` (≈2.5–3 GB with
  PyTorch CPU) so the main app stays light; model files are kept in `Voices\models` on the data drive. Expect it to be
  several times slower than real time on an i5-8250U.
If no cloning engine is available, EduAnimate says so — it never narrates a "personal voice" with a generic voice.

**Languages** (Voice Studio → Generate narration shows this matrix for the project language):

| | Text generation | Speech (TTS) | Voice cloning | Notes |
|---|---|---|---|---|
| English | local templates; cloud Qwen2.5 | Kokoro, Piper, Windows, MMS | Chatterbox, XTTS-v2 | good |
| Hindi | local phrases only; cloud Qwen2.5 | Kokoro Hindi voices, MMS (cloud) | Chatterbox, XTTS-v2 | Devanagari font + libraqm for on-screen text |
| Urdu | local phrases only; cloud Qwen2.5 (review) | **cloud only**: MMS-TTS Urdu (CC-BY-NC-4.0, basic quality), or a Windows Urdu voice if installed | **not available** | Urdu script and RTL kept; Urdu punctuation normalised |
| Roman Urdu | local phrases; cloud Qwen2.5 | English voices + editable pronunciation lexicon (**approximate**, must be acknowledged) | Chatterbox/XTTS in English mode (approximate) | text stays as written |

EduAnimate never replaces a requested language with another one: if no voice for the lecture language is available it
stops and lists the options.

**Voice and screen stay together.** Narration is generated sentence by sentence and the exact time of every spoken
sentence is stored. Each bullet, flowchart step, formula symbol, concept-map term and quiz question appears and is
written *while* the matching sentence is spoken; the current flowchart step is highlighted and a token travels to it.
Long lists continue on a new "page" instead of being squeezed, and lines are shown as complete sentences.

**Cleaner cloned voices.** Personal-voice narration is cleaned automatically (hiss reduction, even loudness and an
adaptive gate that quietens breaths and noise between words, without changing timing). The best results still come
from a quiet 15–30 s sample without loud breathing.

## 5. Optional cloud processing (Google Colab / Kaggle)

The laptop never depends on the cloud. When you want AI-generated scripts or Urdu/Hindi neural narration:

1. **Rendering Center → Cloud tab** → confirm the privacy checkbox → **Create job ZIP**
   (contains `project_manifest.json`, `project_settings.json`, `document_content.json`, `chapter_scripts/`,
   `source_references.json`, `scene_configuration/`, `required_assets/` — no credentials, voice samples or local paths).
2. **Colab:** open `cloud/eduanimate_colab.ipynb` at <https://colab.research.google.com> (File → Upload notebook),
   optionally select a T4 GPU, run all cells, upload the job ZIP when asked. Mount Google Drive (default) so
   checkpoints survive a disconnect.
   **Kaggle:** create a notebook from `cloud/eduanimate_kaggle.ipynb`, add the job ZIP as a Dataset, turn **Internet on**,
   run all. Checkpoints are kept in `/kaggle/working`.
3. The notebook checks CPU/RAM/GPU/GPU-memory/disk, picks a Qwen2.5 Instruct model that fits (7B 4-bit, 3B, 1.5B or
   0.5B — or set `model_id` yourself), generates scripts chunk by chunk with JSON validation, unloads the model,
   narrates with the voice you chose (Kokoro, Meta MMS-TTS for Urdu, or your consented personal voice via
   Chatterbox/XTTS-v2 — it stops with an explanation if that voice cannot run), renders scenes and chapters with the same engine as
   the app, combines them and writes `job_…_result.zip`. If no model can be loaded it says so and uses the rule-based
   generator. Scripts you approved locally are kept unless `regenerate_approved` is set.
4. **Re-running after a disconnect** continues from the last completed chapter. Unsaved state of a dead runtime cannot
   be recovered — files you already downloaded are always safe.
   With `"rerender_old_videos": True` (default), chapters made by an older version are re-rendered with the newest
   animations while their existing narration is reused (no voice re-generation).
5. Download the result ZIP → **Cloud tab → Validate & import**. The package is checked (project ID, chapter IDs,
   manifest, file paths, file types/content, no executables, no path traversal, zip-bomb limits). Existing videos or
   approved scripts are only replaced after you confirm; the original package is kept in
   `Projects\<id>\imports\<job>\`.

After editing the core engine, rebuild the notebooks with `python scripts\build_notebooks.py`
(both notebooks embed the same `backend/eduanimate_core` package).

## 5b. Tutorial Voiceover (screen recording + your cloned voice)

Make a narrated walkthrough of any app (for example this project) **without your real voice in the video**:

1. Record the screen with the **microphone off**: `Win + Alt + R` (Xbox Game Bar) or OBS Studio, saved as MP4.
   Move slowly and pause briefly on each step.
2. Open **Tutorial Voiceover** in the sidebar and upload the recording.
3. Play it and press **Mark** where each step starts, then type what to say (English). Or click **Paste as text** and
   paste lines such as `00:12 First, I create a new project and upload my document.`
4. Choose your consented **personal voice** (Voice Studio → Create profile, English) and click **Generate voice**.
   Locally this needs the cloning add-on (`install_voice_cloning.bat`). Faster: **Export for Colab** → upload the
   `…_voiceover_job.zip` to the same Colab notebook → run it → **Import Colab result**. Only the text lines (and, with
   your explicit permission, the voice sample) are uploaded; **the recording never leaves the laptop**.
5. Click **Render MP4**. Each line starts exactly at its mark. If a sentence is longer than its step, the picture holds
   on the last frame until the sentence ends, so voice and screen never drift apart. The recording's own sound is
   removed; subtitles are added (soft track + `.srt`).

A short opening card ("The narration in this video is an AI-generated version of my own voice…") is on by default;
you can edit or turn it off. Only new or edited lines are re-generated; cut parts are cached, so re-rendering after a
small change is quick. Files: `D:\EduAnimateAI\Tutorials\<id>\` (`output\` holds the MP4 and SRT).

## 6. Storage layout (default `D:\EduAnimateAI`)

```
D:\EduAnimateAI
  eduanimate.db      SQLite database          settings.json   user settings
  Projects\<id>\     project.json snapshot, imported cloud results
  Uploads\<id>\      original documents (never deleted automatically)
  Extracted\<id>\    extraction results (blocks + references)
  Scripts\<id>\      chapter script JSON
  Audio\<id>\        narration WAVs + checkpoints
  Animations\<id>\   scene JSON + per-scene render cache (resume)
  Videos\<id>\       chapters\*.mp4, subtitles\*.srt, final\lecture.mp4 + .srt
  Tutorials\<id>\  screen recording, line audio, output\<name>.mp4 + .srt
  Exports\  Backups\  Temp\  Logs\  Voices\
```
C: holds only the code, `.venv` and `node_modules`. Storage monitoring warns before rendering if less than the
configured minimum (default **5 GB**) would remain free. *Settings → Storage → Clean temporary files* removes only
temporary/partial files.

## 7. Performance notes (i5-8250U, 8 GB)

* Processing is sequential: one job at a time, one chapter at a time, frames streamed to FFmpeg (never held in RAM).
* Each finished scene and chapter is saved; re-rendering skips unchanged scenes, so cancel/resume is cheap.
* Measured on a 2-core cloud CPU while developing: ~11 minutes of 720p lecture rendered in ~80 s (≈8× real time),
  ~0.5–1 MB per minute with a silent track; speech audio adds ~1 MB per minute. Your laptop should be similar or faster.
* For the fastest renders use 720p, 25 fps and *Edge smoothing: Off*.

## 8. Tests

```
.venv\Scripts\python -m pytest            (all tests)
.venv\Scripts\python -m pytest tests\test_e2e.py -s   (end-to-end demonstration)
```
Speech tests need a real voice: set `EDUANIMATE_TEST_VOICES` to a folder with a Piper voice and/or a `kokoro` folder
(your installed `D:\EduAnimateAI\Voices` works). Without one, those tests are skipped — never faked.
`test_e2e.py` starts a real server, uploads `samples/sample_lecture.pdf`, extracts it, organises chapters, generates,
edits and approves a script, narrates it with a real voice and checks the MP4's audio contains speech, builds the
scenes, renders an MP4, kills the server, restarts it and checks that the project and video are still there. A second
test kills the server in the middle of a render and verifies that **Resume** skips the finished chapters.
Sample documents: `samples/sample_lecture.{pdf,docx,pptx,txt}` (regenerate with `python samples\make_samples.py`).

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `start.bat` says backend did not start | look at `D:\EduAnimateAI\Logs\server.log`; run `stop.bat` if port 8000 is busy; run `setup.bat` again |
| "FFmpeg not found" | install FFmpeg (section 1) or set its folder in Settings → Tools & paths |
| Piper/Kokoro failed to install | use Python 3.11/3.12; Windows built-in voices still work |
| "cannot be rendered as a narrated video" | generate narration for those chapters in Voice Studio (or explicitly choose Silent Video Mode) |
| Voice download fails | the app tries Hugging Face and then a GitHub mirror; check your internet connection |
| Scanned PDF pages "not extracted" | install Tesseract, then Document Analysis → *Re-extract with OCR* |
| Urdu text looks disconnected in videos | Pillow needs libraqm for Arabic-script shaping; use the cloud notebook or English/Roman-Urdu on-screen text |
| Low disk space warning | clean temporary files, delete old renders, or use cloud rendering |

## 10. Honest limitations

* Local scripts are rule-based: they reorganise and explain *your* material, they do not "understand" it like an LLM.
  Derivations not present in the source are not invented (use the cloud notebook or the editor).
* Urdu speech is only available through the cloud notebook (MMS-TTS, non-commercial licence, basic quality) or a
  Windows Urdu voice if one is installed; no verified free cloning model supports Urdu. Roman Urdu is read by English
  voices and sounds approximate.
* Personal-voice cloning (Chatterbox / XTTS-v2) was implemented against the published APIs but could not be run in
  the development sandbox (model downloads from Hugging Face were blocked there). The consent, storage, packaging,
  language checks and error paths are tested; the first real run happens on your laptop add-on or in Colab/Kaggle.
* Animations are template-based 2D vector scenes, not free-form cinematic AI video.
* The cloud LLM path was verified with a stubbed model and the rule-based fallback; actual model quality and speed
  depend on the free Colab/Kaggle resources available on the day.

## 11. Project structure

```
backend/
  eduanimate_core/   processing engine (no web/DB deps; embedded in the notebooks)
    extraction.py chapters.py content.py formula.py script_schema.py scenes.py rasterizer.py svg_export.py
    fonts.py tts.py subtitles.py video.py pipeline.py packaging.py hardware.py cloud_pipeline.py
    voice_engines.py audio_quality.py languages.py clone_engines.py
  app/               FastAPI app: main.py config.py database.py jobs.py services.py storage.py routers/
  init_db.py check_system.py voice_clone_worker.py (runs in the optional .venv-voice)
frontend/            React + Vite + Tailwind UI (12 pages)
cloud/               eduanimate_colab.ipynb, eduanimate_kaggle.ipynb
samples/             sample lecture in 4 formats + generator
scripts/             build_notebooks.py, run_backend.bat
tests/               unit, API and end-to-end tests
setup.bat start.bat stop.bat check_system.bat install_voice_cloning.bat requirements-local.txt requirements-cloud.txt
```
