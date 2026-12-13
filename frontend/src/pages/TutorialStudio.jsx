import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown, ArrowUp, AudioLines, Cloud, Combine, Crosshair, Download, Film, Play, Plus, Save, Trash2, Upload, Video, Volume2, Wand2,
} from 'lucide-react'
import { api, estimateSeconds, fileUrl, fmtDate, fmtDuration, vttUrl } from '../api'
import { Alert, Badge, Card, Empty, JobCard, PageHeader, Spinner, useApi, useJob, useToast } from '../components/ui'

const EXAMPLE = `00:00 This is EduAnimate AI, a tool that turns study material into narrated, animated video lectures.
00:12 First, I create a new project and upload my document about Retrieval-Augmented Generation.
00:35 The app reads every page and splits the content into chapters automatically.`

const fmtT = (t) => {
  t = Math.max(0, t || 0)
  const m = Math.floor(t / 60), s = t - m * 60
  return `${String(m).padStart(2, '0')}:${s.toFixed(1).padStart(4, '0')}`
}
const parseT = (s) => {
  s = String(s).trim().replace(',', '.')
  if (/^\d+(\.\d+)?$/.test(s)) return parseFloat(s)
  const p = s.split(':').map(Number)
  if (p.some(isNaN) || p.length < 2 || p.length > 3) return null
  return p.reduce((a, b) => a * 60 + b, 0)
}

export default function TutorialStudio() {
  const list = useApi('/api/tutorials')
  const [tid, setTid] = useState(null)
  useEffect(() => { if (!tid && list.data?.length) setTid(list.data[0].id) }, [list.data]) // eslint-disable-line
  return (
    <div className="space-y-4">
      <PageHeader icon={Video} title="Tutorial Voiceover"
        subtitle="Record your screen without speaking, write what to say at each moment, and EduAnimate speaks it in your (cloned) voice — perfectly in sync." />
      <div className="grid lg:grid-cols-4 gap-4">
        <div className="space-y-4">
          <NewTutorial onCreated={(t) => { list.reload(); setTid(t.id) }} />
          <CombineCard list={list.data} />
          <Card title="My tutorials" bodyClass="p-2">
            {!list.data ? <Spinner /> : !list.data.length ? <p className="muted p-3">None yet.</p> :
              list.data.map((t) => (
                <button key={t.id} onClick={() => setTid(t.id)}
                  className={`w-full text-left px-3 py-2 rounded-lg text-sm ${tid === t.id ? 'bg-brand-50 dark:bg-brand-900/30 text-brand-700 dark:text-brand-300' : 'hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
                  <div className="font-medium truncate">{t.name}</div>
                  <div className="text-xs text-slate-500">{fmtDuration(t.duration)} · {t.lines} lines {t.video && '· video ready'}</div>
                </button>
              ))}
          </Card>
          <HowTo />
        </div>
        <div className="lg:col-span-3">
          {tid ? <Editor key={tid} tid={tid} onDeleted={() => { setTid(null); list.reload() }} onChanged={() => list.reload(true)} />
            : <Card><Empty icon={Video} title="Start with a screen recording">Upload a recording on the left. Record it with <b>Win + Alt + R</b> (Xbox Game Bar, microphone off) or OBS Studio.</Empty></Card>}
        </div>
      </div>
    </div>
  )
}

function HowTo() {
  return (
    <Card title="How it works">
      <ol className="text-sm space-y-1.5 list-decimal pl-4 text-slate-600 dark:text-slate-400">
        <li>Record the screen <b>with the microphone off</b> (Win + Alt + R, or OBS). Move slowly and pause on each step.</li>
        <li>Upload the MP4 here.</li>
        <li>Play it and press <b>Mark</b> where each step starts, then type what to say (English).</li>
        <li>Choose your personal voice and click <b>Generate voice</b> (on this laptop, or in Colab).</li>
        <li><b>Render</b>. If a sentence is longer than the step, the picture holds still until the sentence ends.</li>
      </ol>
      <p className="text-xs text-slate-500 mt-2">Your recording's own sound is removed. Only your cloned voice is heard.</p>
    </Card>
  )
}

function NewTutorial({ onCreated }) {
  const toast = useToast()
  const [file, setFile] = useState(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const create = async () => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('name', name)
    setBusy(true)
    try { const t = await api.upload('/api/tutorials', fd); toast('Recording uploaded', 'success'); setFile(null); setName(''); onCreated(t) }
    catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  return (
    <Card title="New tutorial">
      <div className="space-y-2">
        <input className="input" placeholder="Name, e.g. EduAnimate app tour" value={name} onChange={(e) => setName(e.target.value)} />
        <input type="file" accept=".mp4,.mkv,.webm,.mov,.avi,video/*" className="text-sm w-full" onChange={(e) => setFile(e.target.files[0] || null)} />
        <p className="text-xs text-slate-500">MP4 plays best in the editor (Game Bar and OBS can both record MP4).</p>
        <button className="btn-primary w-full" disabled={!file || busy} onClick={create}><Upload className="w-4 h-4" />{busy ? 'Uploading…' : 'Upload recording'}</button>
      </div>
    </Card>
  )
}

// ================================================================== editor
function Editor({ tid, onDeleted, onChanged }) {
  const toast = useToast()
  const tut = useApi(`/api/tutorials/${tid}`)
  const voices = useApi('/api/voices')
  const [lines, setLines] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [now, setNow] = useState(0)
  const [textMode, setTextMode] = useState(false)
  const [text, setText] = useState('')
  const [jobId, setJobId] = useState(null)
  const vid = useRef(null)
  const audio = useRef(null)
  const job = useJob(jobId, (j) => { toast(j.message || j.status, j.status === 'completed' ? 'success' : 'error'); tut.reload(true); onChanged() })
  const t = tut.data

  useEffect(() => { if (t && (!lines || !dirty)) { setLines(t.lines); setText(t.script_text) } }, [t]) // eslint-disable-line

  const planById = useMemo(() => Object.fromEntries((t?.plan?.lines || []).map((p) => [p.id, p])), [t])
  const current = useMemo(() => {
    if (!lines) return -1
    let k = -1
    lines.forEach((ln, i) => { if (ln.time <= now + 0.05) k = i })
    return k
  }, [lines, now])

  if (tut.error) return <Alert type="error">{tut.error.message}</Alert>
  if (!t || !lines) return <Spinner />

  const put = async (body) => {
    try { const r = await api.put(`/api/tutorials/${tid}`, body); tut.setData(r); setLines(r.lines); setText(r.script_text); setDirty(false); onChanged(); return r }
    catch (e) { toast(e.message, 'error'); return null }
  }
  const saveLines = () => put({ lines: lines.filter((l) => l.text.trim()) })
  const edit = (i, patch) => { setLines(lines.map((l, k) => k === i ? { ...l, ...patch } : l)); setDirty(true) }
  const mark = () => {
    const time = Math.round((vid.current?.currentTime || 0) * 10) / 10
    if (lines.some((l) => Math.abs(l.time - time) < 0.2)) { toast('There is already a line at this moment', 'warning'); return }
    const next = [...lines, { id: '', time, text: '' }].sort((a, b) => a.time - b.time)
    setLines(next); setDirty(true)
    vid.current?.pause()
    setTimeout(() => document.getElementById(`ln-${next.findIndex((l) => l.time === time && !l.id)}`)?.focus(), 50)
  }
  const seek = (s) => { if (vid.current) { vid.current.currentTime = s; vid.current.play() } }
  const playLine = (id) => { if (audio.current) { audio.current.src = `/api/tutorials/${tid}/lines/${id}/audio?ts=${Date.now()}`; audio.current.play() } }
  const running = job && ['processing', 'pending'].includes(job.status)
  const run = async (what) => {
    if (dirty && !(await saveLines())) return
    try { const r = await api.post(`/api/tutorials/${tid}/${what}`, {}); setJobId(r.job_id) } catch (e) { toast(e.message, 'error') }
  }
  const del = async () => {
    if (!window.confirm(`Delete "${t.name}"? This removes the uploaded recording, the generated voice and the finished video.`)) return
    try { await api.del(`/api/tutorials/${tid}?confirm=true`); onDeleted() } catch (e) { toast(e.message, 'error') }
  }
  const plan = t.plan
  const ready = plan && plan.lines.length && plan.lines.every((l) => l.has_audio)

  return (
    <div className="space-y-4">
      <Card title={t.name} actions={<button className="btn-ghost text-red-600" onClick={del}><Trash2 className="w-4 h-4" />Delete</button>}>
        <div className="grid xl:grid-cols-5 gap-4">
          <div className="xl:col-span-3 space-y-2">
            <video ref={vid} src={fileUrl(t.video_url_path)} controls className="w-full rounded-lg bg-black" onTimeUpdate={(e) => setNow(e.target.currentTime)} />
            <div className="flex flex-wrap items-center gap-2">
              <button className="btn-primary" onClick={mark}><Crosshair className="w-4 h-4" />Mark line at {fmtT(now)}</button>
              <span className="text-xs text-slate-500">Recording: {fmtDuration(t.video.duration)} · {t.video.width}×{t.video.height}{t.video.had_audio ? ' · its own sound will be removed' : ''}</span>
            </div>
            {current >= 0 && lines[current]?.text && <div className="text-sm bg-slate-100 dark:bg-slate-800 rounded-lg p-2"><b>Now:</b> {lines[current].text}</div>}
            <KeepSound t={t} now={now} put={put} seek={seek} />
          </div>
          <div className="xl:col-span-2 space-y-3 text-sm">
            <VoicePanel t={t} voices={voices.data} put={put} playLine={playLine} />
          </div>
        </div>
      </Card>

      <Card title={`Script (${lines.length} line${lines.length === 1 ? '' : 's'})`} actions={
        <div className="flex gap-2">
          <button className="btn-secondary py-1" onClick={() => setTextMode(!textMode)}>{textMode ? 'Line editor' : 'Paste as text'}</button>
          {!textMode && <button className="btn-primary py-1" disabled={!dirty} onClick={saveLines}><Save className="w-4 h-4" />{dirty ? 'Save' : 'Saved'}</button>}
        </div>}>
        {textMode ? (
          <div className="space-y-2">
            <p className="text-xs text-slate-500">One line per step: <code>mm:ss</code> then what to say. Lines without a time continue the line above. To keep the recording's own sound (a voice sample, a video playing), add a line like <code>05:10 - 05:42 [original sound]</code>.</p>
            <textarea className="input font-mono text-xs h-64" value={text} placeholder={EXAMPLE} onChange={(e) => setText(e.target.value)} />
            <button className="btn-primary" onClick={async () => { if (await put({ script_text: text })) setTextMode(false) }}>Apply script</button>
          </div>
        ) : !lines.length ? (
          <Empty title="No lines yet">Play the recording and press <b>Mark</b> where each step begins, or use <b>Paste as text</b>.</Empty>
        ) : (
          <div className="space-y-2">
            {lines.map((ln, i) => {
              const p = planById[ln.id]
              const next = lines[i + 1]?.time ?? t.video.duration
              const slot = next - ln.time
              const est = p?.duration ?? estimateSeconds(ln.text, 150)
              const over = est + 0.5 - slot
              return (
                <div key={ln.id || `new-${i}`} className={`flex gap-2 items-start border rounded-lg p-2 ${i === current ? 'border-brand-400 bg-brand-50/50 dark:bg-brand-900/10' : 'border-slate-200 dark:border-slate-800'}`}>
                  <div className="w-24 shrink-0 space-y-1">
                    <input className="input py-1 font-mono text-xs" defaultValue={fmtT(ln.time)} key={ln.time}
                      onBlur={(e) => { const v = parseT(e.target.value); if (v == null || v >= t.video.duration) { e.target.value = fmtT(ln.time); toast('Invalid time', 'warning') } else edit(i, { time: v }) }} />
                    <button className="btn-ghost py-0.5 text-xs w-full" onClick={() => seek(ln.time)}><Play className="w-3 h-3" />Watch</button>
                  </div>
                  <textarea id={`ln-${i}`} className="input text-sm h-16 flex-1" value={ln.text} placeholder="What should be said here?"
                    onChange={(e) => edit(i, { text: e.target.value })} />
                  <div className="w-36 shrink-0 text-xs space-y-1">
                    <div>Step: {slot.toFixed(1)} s</div>
                    <div>Speech: {p?.duration != null ? `${p.duration.toFixed(1)} s` : `≈${est.toFixed(1)} s`}</div>
                    {p?.has_audio ? <button className="btn-ghost py-0.5 text-xs" onClick={() => playLine(ln.id)}><AudioLines className="w-3 h-3" />Listen</button> : <Badge color="gray">no voice yet</Badge>}
                    {over > 0 && ln.text && <div className="text-amber-700 dark:text-amber-400">Picture holds {over.toFixed(1)} s</div>}
                  </div>
                  <button className="btn-ghost p-1 text-slate-400" title="Remove line" onClick={() => { setLines(lines.filter((_, k) => k !== i)); setDirty(true) }}><Trash2 className="w-4 h-4" /></button>
                </div>
              )
            })}
            <button className="btn-secondary py-1" onClick={() => { setLines([...lines, { id: '', time: Math.min(t.video.duration - 0.5, (lines.at(-1)?.time ?? -5) + 5), text: '' }]); setDirty(true) }}><Plus className="w-4 h-4" />Add line</button>
          </div>
        )}
      </Card>

      <div className="grid md:grid-cols-2 gap-4">
        <Card title="Generate the voice">
          <div className="space-y-2 text-sm">
            <p className="muted">Only new or changed lines are generated; finished lines are kept.</p>
            <button className="btn-primary w-full" disabled={running || !lines.length || !t.voice_id} onClick={() => run('narrate')}><Wand2 className="w-4 h-4" />Generate voice on this laptop</button>
            <CloudPanel t={t} reload={(d) => { tut.setData(d); onChanged() }} />
          </div>
        </Card>
        <Card title="Disclosure and quality">
          <Disclosure t={t} put={put} />
        </Card>
      </div>

      <Card title="Render the tutorial video">
        {t.plan_error && <Alert type="error">{t.plan_error}</Alert>}
        {plan && (
          <div className="space-y-3 text-sm">
            <div className="flex flex-wrap gap-4">
              <span>Final length: <b>{fmtDuration(plan.total)}</b></span>
              <span>Recording: {fmtDuration(t.video.duration)}</span>
              <span>Pauses added: {plan.lines.filter((l) => l.freeze > 0).length} ({plan.lines.reduce((a, l) => a + l.freeze, 0).toFixed(1)} s)</span>
              <span>Lines with voice: {plan.lines.filter((l) => l.has_audio).length}/{plan.lines.length}</span>
            </div>
            {plan.warnings.map((w, i) => <Alert key={i} type="warning">{w}</Alert>)}
            <button className="btn-primary" disabled={running || !ready || dirty} onClick={() => run('render')}><Film className="w-4 h-4" />Render MP4</button>
            {dirty && <span className="text-xs text-amber-700 ml-2">Save the script first.</span>}
          </div>
        )}
        {job && <div className="mt-3"><JobCard job={job} onCancel={(id) => api.post(`/api/jobs/${id}/cancel`)} /></div>}
        {t.result && (
          <div className="mt-4 space-y-2">
            {t.result.stale && <Alert type="warning">The script, voice or settings changed after this video was made. Render again to update it.</Alert>}
            <video src={fileUrl(t.result.video)} controls className="w-full rounded-lg bg-black">
              <track kind="subtitles" src={vttUrl(t.result.subtitles)} srcLang="en" label="English" default />
            </video>
            <div className="flex flex-wrap gap-2 items-center text-sm">
              <a className="btn-primary" href={fileUrl(t.result.video, true)}><Download className="w-4 h-4" />Download MP4</a>
              <a className="btn-secondary" href={fileUrl(t.result.subtitles, true)}><Download className="w-4 h-4" />Subtitles (SRT)</a>
              <span className="muted">{fmtDuration(t.result.duration)} · {t.result.width}×{t.result.height} · {fmtDate(new Date(t.result.created * 1000).toISOString())}</span>
            </div>
          </div>
        )}
      </Card>
      <audio ref={audio} className="hidden" />
    </div>
  )
}

function VoicePanel({ t, voices, put }) {
  const toast = useToast()
  const [speed, setSpeed] = useState(t.speed)
  if (!voices) return <Spinner />
  const std = voices.standard.filter((v) => v.language_family === 'en')
  const prof = voices.profiles.filter((p) => p.language === 'en')
  const cloneOk = voices.engines.find((e) => e.id === 'profile')?.available
  const isProfile = (t.voice_id || '').startsWith('profile:')
  return (
    <div className="space-y-3">
      <div>
        <label className="label">Voice (the script is English)</label>
        <select className="input" value={t.voice_id || ''} onChange={(e) => put({ voice_id: e.target.value })}>
          <option value="">Choose a voice…</option>
          {prof.length > 0 && <optgroup label="My personal voices (consented)">{prof.map((p) => <option key={p.id} value={`profile:${p.id}`}>{p.name} ({p.speaker_name}) — {p.engine}</option>)}</optgroup>}
          {std.length > 0 && <optgroup label="Standard voices (for a quick test)">{std.map((v) => <option key={v.id} value={v.id}>{v.name} — {v.engine}</option>)}</optgroup>}
        </select>
        {!prof.length && <p className="text-xs text-slate-500 mt-1">No English personal voice yet. Create one in Voice Studio → Create profile.</p>}
        {isProfile && !cloneOk && <p className="text-xs text-amber-700 mt-1">The cloning model is not installed on this laptop. Use “Export for Colab” below (faster anyway), or install the add-on.</p>}
        {isProfile && <p className="text-xs text-slate-500 mt-1">Background breath/hiss is cleaned automatically for cloned voices.</p>}
      </div>
      <div>
        <label className="label">Speaking speed: {speed.toFixed(2)}×</label>
        <input type="range" min="0.8" max="1.3" step="0.05" value={speed} className="w-full" onChange={(e) => setSpeed(parseFloat(e.target.value))}
          onMouseUp={() => speed !== t.speed && put({ speed })} onTouchEnd={() => speed !== t.speed && put({ speed })} onKeyUp={() => speed !== t.speed && put({ speed }).then(() => toast('Speed saved', 'success'))} />
        <p className="text-xs text-slate-500">Changing voice or speed means the lines are generated again.</p>
      </div>
    </div>
  )
}

function Disclosure({ t, put }) {
  const [d, setD] = useState(t.disclosure)
  const [res, setRes] = useState(t.resolution)
  const changed = JSON.stringify(d) !== JSON.stringify(t.disclosure) || res !== t.resolution
  return (
    <div className="space-y-2 text-sm">
      <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={d.enabled} onChange={(e) => setD({ ...d, enabled: e.target.checked })} />
        <span>Start with a short card saying the narration is an AI-cloned voice <span className="text-slate-500">(recommended — honest, and it shows off your project)</span></span></label>
      {d.enabled && <>
        <textarea className="input h-16" value={d.text} onChange={(e) => setD({ ...d, text: e.target.value })} />
        <input className="input" placeholder="Small line under it (optional), e.g. Fatima — EduAnimate AI, Final Year Project" value={d.subtitle} onChange={(e) => setD({ ...d, subtitle: e.target.value })} />
        <label className="label">Card length: {d.seconds} s</label>
        <input type="range" min="2" max="8" step="0.5" value={d.seconds} className="w-full" onChange={(e) => setD({ ...d, seconds: parseFloat(e.target.value) })} />
      </>}
      <label className="label">Video size</label>
      <select className="input" value={res} onChange={(e) => setRes(e.target.value)}>
        <option value="1080p">1080p (sharp screen text, recommended)</option>
        <option value="720p">720p (smaller file)</option>
        <option value="source">Same as the recording</option>
      </select>
      <button className="btn-primary" disabled={!changed} onClick={() => put({ disclosure: d, resolution: res })}><Save className="w-4 h-4" />Save</button>
    </div>
  )
}

function CloudPanel({ t, reload }) {
  const toast = useToast()
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [exp, setExp] = useState(null)
  const isProfile = (t.voice_id || '').startsWith('profile:')
  const doExport = async () => {
    setBusy(true)
    try { setExp(await api.post(`/api/tutorials/${t.id}/cloud/export`, { confirm_voice_upload: confirm })) }
    catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const doImport = async (file) => {
    const fd = new FormData()
    fd.append('file', file)
    setBusy(true)
    try {
      const r = await api.upload(`/api/tutorials/${t.id}/cloud/import`, fd)
      toast(`Imported voice for ${r.imported} line(s)` + (r.warning ? `\n${r.warning}` : ''), r.warning ? 'warning' : 'success')
      reload(r.tutorial)
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  return (
    <details className="border border-slate-200 dark:border-slate-800 rounded-lg p-2">
      <summary className="cursor-pointer font-medium flex items-center gap-2"><Cloud className="w-4 h-4" />Generate in Google Colab instead (faster with a GPU)</summary>
      <div className="space-y-2 mt-2">
        <p className="text-xs text-slate-500">Only the script lines{isProfile ? ' and your consented voice sample' : ''} are packed. <b>The screen recording stays on this laptop.</b> Open the same EduAnimate Colab notebook, upload this ZIP, run it, and import the result here.</p>
        {isProfile && <label className="flex items-start gap-2 text-xs"><input type="checkbox" className="mt-0.5" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />I allow my voice sample to be uploaded to Colab/Kaggle for this job (the profile must also have “Allow cloud processing” on in Voice Studio).</label>}
        <button className="btn-secondary w-full" disabled={busy || !t.lines.length || !t.voice_id} onClick={doExport}><Cloud className="w-4 h-4" />Export for Colab</button>
        {exp && <Alert type="success">Job ready ({exp.size_mb} MB): <a className="underline" href={fileUrl(exp.path, true)}>download the ZIP</a><br /><span className="text-xs break-all">{exp.absolute_path}</span></Alert>}
        <label className="btn-secondary w-full cursor-pointer"><Upload className="w-4 h-4" />Import Colab result (…_voiceover_result.zip)
          <input type="file" accept=".zip" className="hidden" onChange={(e) => e.target.files[0] && doImport(e.target.files[0])} /></label>
      </div>
    </details>
  )
}

const fmtR = (k) => `${fmtT(k.start)} – ${fmtT(k.end)}`

function KeepSound({ t, now, put, seek }) {
  const toast = useToast()
  const [start, setStart] = useState(null)
  const keep = t.keep_sound || []
  if (!t.video.had_audio) {
    return <p className="text-xs text-slate-500">This recording has no sound track, so “Keep original sound” is not available. (Record with desktop audio on if you want to play a voice sample or a video in the tutorial.)</p>
  }
  const save = (k) => put({ keep_sound: k })
  const end = async () => {
    if (start == null || now - start < 0.3) { toast('Press “Sound starts here” first, then play to the end of the sound', 'warning'); return }
    if (await save([...keep, { start, end: Math.round(now * 10) / 10, gain: 1 }])) setStart(null)
  }
  return (
    <div className="border border-slate-200 dark:border-slate-800 rounded-lg p-2 text-sm space-y-2">
      <div className="font-medium flex items-center gap-2"><Volume2 className="w-4 h-4" />Keep original sound</div>
      <p className="text-xs text-slate-500">Everywhere else the recording's sound is removed. Keep it where the sound itself matters, for example when you play your voice sample or a finished video. Don't put a script line inside these stretches.</p>
      <div className="flex flex-wrap gap-2">
        <button className="btn-secondary py-1" onClick={() => setStart(Math.round(now * 10) / 10)}>Sound starts here ({fmtT(now)})</button>
        <button className="btn-secondary py-1" disabled={start == null} onClick={end}>Sound ends here</button>
        {start != null && <span className="text-xs text-brand-700 self-center">Started at {fmtT(start)} — play to the end of the sound</span>}
      </div>
      {keep.map((k, i) => (
        <div key={i} className="flex items-center gap-2 text-xs">
          <Badge color="blue">{fmtR(k)}</Badge>
          <button className="btn-ghost py-0.5 text-xs" onClick={() => seek(k.start)}><Play className="w-3 h-3" />Watch</button>
          <select className="input py-0.5 w-36 text-xs" value={k.gain} onChange={(e) => save(keep.map((x, j) => j === i ? { ...x, gain: parseFloat(e.target.value) } : x))}>
            <option value="0.6">Volume 60%</option><option value="1">Volume 100%</option><option value="1.5">Volume 150%</option><option value="2">Volume 200%</option>
          </select>
          <button className="btn-ghost p-1 text-slate-400" title="Remove" onClick={() => save(keep.filter((_, j) => j !== i))}><Trash2 className="w-3.5 h-3.5" /></button>
        </div>
      ))}
    </div>
  )
}

function CombineCard({ list }) {
  const toast = useToast()
  const combined = useApi('/api/tutorials-combined')
  const [order, setOrder] = useState(null)
  const [pick, setPick] = useState({})
  const [name, setName] = useState('EduAnimate AI full tutorial')
  const [jobId, setJobId] = useState(null)
  const job = useJob(jobId, (j) => { toast(j.message || j.status, j.status === 'completed' ? 'success' : 'error'); combined.reload(true) })
  const done = (list || []).filter((t) => t.video)
  useEffect(() => { setOrder([...done].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((t) => t.id)) }, [list]) // eslint-disable-line
  if (!done.length || !order) return null
  const byId = Object.fromEntries(done.map((t) => [t.id, t]))
  const ids = order.filter((id) => byId[id])
  const chosen = ids.filter((id) => pick[id] ?? true)
  const move = (i, d) => { const o = [...ids]; [o[i], o[i + d]] = [o[i + d], o[i]]; setOrder(o) }
  const go = async () => {
    try { const r = await api.post('/api/tutorials-combine', { ids: chosen, name }); setJobId(r.job_id) } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Card title="Combine into one video">
      <div className="space-y-2 text-sm">
        <p className="text-xs text-slate-500">Finished parts, joined in this order. Only the first part's opening card is shown once.</p>
        {ids.map((id, i) => (
          <div key={id} className="flex items-center gap-1">
            <input type="checkbox" checked={pick[id] ?? true} onChange={(e) => setPick({ ...pick, [id]: e.target.checked })} />
            <span className="flex-1 truncate">{i + 1}. {byId[id].name}</span>
            <button className="btn-ghost p-0.5" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="w-3.5 h-3.5" /></button>
            <button className="btn-ghost p-0.5" disabled={i === ids.length - 1} onClick={() => move(i, 1)}><ArrowDown className="w-3.5 h-3.5" /></button>
          </div>
        ))}
        <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn-primary w-full" disabled={chosen.length < 2 || (job && ['processing', 'pending'].includes(job.status))} onClick={go}><Combine className="w-4 h-4" />Combine {chosen.length} parts</button>
        {job && <JobCard job={job} onCancel={(id) => api.post(`/api/jobs/${id}/cancel`)} />}
        {(combined.data || []).map((c) => (
          <div key={c.id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-2 space-y-1">
            <div className="font-medium truncate">{c.name}</div>
            <div className="text-xs text-slate-500">{fmtDuration(c.duration)} · {c.parts} parts</div>
            <video src={fileUrl(c.video)} controls className="w-full rounded bg-black"><track kind="subtitles" src={vttUrl(c.subtitles)} srcLang="en" label="English" /></video>
            <a className="btn-primary w-full py-1" href={fileUrl(c.video, true)}><Download className="w-4 h-4" />Download</a>
          </div>
        ))}
      </div>
    </Card>
  )
}
