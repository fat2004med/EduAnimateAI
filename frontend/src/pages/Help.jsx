import React from 'react'
import { HelpCircle } from 'lucide-react'
import { Card, PageHeader } from '../components/ui'

const STEPS = [
  ['Create a project', 'New Lecture → give it a name and language.'],
  ['Upload material', 'Drop PDF, DOCX, PPTX or TXT files. Text, headings, lists, tables and formulas are extracted with page/slide references. Pages that cannot be read are listed — nothing is hidden.'],
  ['Check chapters', 'Document Analysis shows every extracted block. Rename, reorder, merge or delete chapters.'],
  ['Generate & edit scripts', 'Script Editor builds a beginner-friendly script per chapter: introduction, objectives, prerequisites, basic & detailed explanations, terms, definitions, formulas with every symbol explained, worked examples, practical examples, common mistakes, summary and revision questions. Each section is labelled "From source" or "Supplementary".'],
  ['Approve', 'Approve each chapter script. Narration and rendering only use approved scripts.'],
  ['Narrate', 'Voice Studio: install Kokoro or a Piper voice once (size & licence shown), preview, set the speed and generate narration. Rendering requires real speech; a video without speech is only made if you explicitly choose Silent Video Mode.'],
  ['Personal voice (optional)', 'Voice Studio → Create voice profile: record or upload 15–30 s of your own voice (or a voice you have explicit permission to use), check the quality report and confirm consent. Cloned narration runs in the cloud notebook or with the optional install_voice_cloning.bat add-on.'],
  ['Preview scenes', 'Animation Studio shows every animated scene and lets you change its visual template (whiteboard, formula, flowchart, chart, classroom cartoon, neural network…).'],
  ['Render', 'Rendering Center renders chapter by chapter on the CPU, saves each finished chapter and combines them into one MP4 with subtitles. Cancel any time; Resume continues from the last finished scene.'],
]

const FAQ = [
  ['Does it need a GPU, Ollama or paid APIs?', 'No. Everything in local mode runs on the CPU with lightweight libraries. The cloud notebooks are optional and free.'],
  ['How long does rendering take?', 'Whiteboard scenes render several times faster than real time on an i5-8250U. A 60-minute lecture typically takes 10–20 minutes at 720p (plus narration time). Use 720p and supersampling "Off" for the fastest results.'],
  ['How much disk space is needed?', 'About 1.5–4 MB per minute of 720p video (speech audio included), plus the same again for temporary scene files during rendering. The app warns you before starting if space is short and always keeps 5 GB free by default.'],
  ['Urdu / Roman Urdu / Hindi?', 'Hindi: Kokoro Hindi voices locally, MMS in the cloud, cloning supported. Urdu: speech only via the cloud notebook (MMS-TTS) or an installed Windows Urdu voice; no free cloning model supports Urdu. Roman Urdu: English voices with an editable pronunciation lexicon (approximate). EduAnimate never swaps in another language.'],
  ['Which voice-cloning licence applies?', 'Chatterbox Multilingual is MIT licensed (commercial use allowed, adds an inaudible watermark). XTTS-v2 is under the Coqui Public Model License: non-commercial use only — you must accept it per profile.'],
  ['What happens if Colab or Kaggle disconnects?', 'Files you already downloaded are safe. If the notebook saves checkpoints to Google Drive (Colab) or /kaggle/working (Kaggle), re-run the notebook with the same job ZIP: completed chapters are skipped. Unsaved state in a dead runtime cannot be recovered.'],
  ['Scanned PDFs', 'Install Tesseract OCR (optional) and re-extract with OCR. Without it, scanned pages are reported as "not extracted".'],
  ['Where is my data?', 'Everything is in D:\\EduAnimateAI (or the folder chosen in setup): Projects, Uploads, Extracted, Scripts, Audio, Animations, Videos, Exports, Backups, Temp, Logs and Voices.'],
]

export default function Help() {
  return (
    <div className="space-y-6 max-w-5xl">
      <PageHeader title="Help & Tutorials" subtitle="How to turn a document into an animated lecture." icon={HelpCircle} />
      <Card title="Step-by-step tutorial">
        <ol className="space-y-3">{STEPS.map(([t, d], i) => <li key={i} className="flex gap-3"><span className="w-7 h-7 shrink-0 rounded-full bg-brand-600 text-white text-sm flex items-center justify-center">{i + 1}</span><div><div className="font-medium">{t}</div><div className="muted">{d}</div></div></li>)}</ol>
      </Card>
      <Card title="Using the free cloud notebooks (optional)">
        <ol className="list-decimal list-inside space-y-1.5 text-sm">
          <li>Rendering Center → Cloud tab → confirm and <b>Create job ZIP</b>.</li>
          <li>Open <code>cloud/eduanimate_colab.ipynb</code> in Google Colab (File → Upload notebook) or <code>cloud/eduanimate_kaggle.ipynb</code> in Kaggle (add the job ZIP as a Dataset).</li>
          <li>Optionally choose a GPU runtime. Edit the CONFIG cell (model, narration engine, resolution).</li>
          <li>Run all cells. The notebook checks CPU/RAM/GPU/disk, picks a suitable Qwen model (or uses the rule-based generator), narrates with MMS-TTS, renders and packages <code>job_…_result.zip</code>.</li>
          <li>Download the result ZIP and import it in the Cloud tab. Everything is validated first; existing files are never overwritten without confirmation.</li>
        </ol>
      </Card>
      <Card title="Tutorial Voiceover: a walkthrough video in your cloned voice">
        <ol className="list-decimal list-inside space-y-1.5 text-sm">
          <li>Record the screen with the microphone off (<b>Win + Alt + R</b> or OBS, MP4).</li>
          <li>Tutorial Voiceover → upload it → press <b>Mark</b> at each step and type what to say (English).</li>
          <li>Choose your personal voice → <b>Generate voice</b> (laptop) or <b>Export for Colab</b> and import the result. The recording itself is never uploaded.</li>
          <li><b>Render MP4</b>: each line starts at its mark; the picture holds still when a sentence needs more time. The recording's own sound is removed.</li>
        </ol>
      </Card>
      <Card title="FAQ & troubleshooting">
        <dl className="space-y-3">{FAQ.map(([q, a]) => <div key={q}><dt className="font-medium">{q}</dt><dd className="muted">{a}</dd></div>)}</dl>
      </Card>
    </div>
  )
}
