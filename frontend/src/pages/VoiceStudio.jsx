import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  AudioLines, CheckCircle2, Download, FileAudio, Library, Mic, MicOff, Play, RefreshCw, ShieldCheck, Square, Trash2,
  Upload, UserRound, Volume2, Wand2,
} from 'lucide-react'
import { api, fileUrl, fmtDate, fmtDuration, LANG_LABELS } from '../api'
import {
  Alert, Badge, Card, Empty, ErrorBox, JobCard, Modal, PageHeader, Spinner, StatusBadge, useApi, useJob, useProject, useToast,
} from '../components/ui'

const READ_ALOUD = 'Please read this aloud in your normal teaching voice: "Hello students. Today we will learn how speed, distance and time are connected. Speed tells us how fast something moves. If a car travels one hundred kilometres in two hours, its average speed is fifty kilometres per hour. Let us look at a few more examples together."'

export default function VoiceStudio() {
  const [tab, setTab] = useState('voices')
  const voices = useApi('/api/voices')
  const tabs = [['voices', 'Standard voices & profiles', Volume2], ['create', 'Create voice profile', UserRound], ['generate', 'Generate narration', Wand2], ['library', 'Audio library', Library]]
  return (
    <div className="space-y-6">
      <PageHeader title="Voice Studio" subtitle="Real spoken narration with local voices, or your own consented personal voice." icon={Mic} />
      <div className="flex gap-1 flex-wrap">{tabs.map(([k, l, I]) => <button key={k} className={tab === k ? 'btn-primary' : 'btn-secondary'} onClick={() => setTab(k)}><I className="w-4 h-4" />{l}</button>)}</div>
      {voices.error && <ErrorBox error={voices.error} onRetry={voices.reload} />}
      {!voices.data ? <Spinner /> : tab === 'voices' ? <VoicesTab voices={voices} /> : tab === 'create' ? <CreateProfile voices={voices} onCreated={() => { voices.reload(); setTab('voices') }} />
        : tab === 'generate' ? <Generate voices={voices} /> : <AudioLibrary />}
    </div>
  )
}

// ================================================================ 1+2. standard voices and profiles
function EngineCard({ e, children }) {
  return (
    <div className="border border-slate-200 dark:border-slate-800 rounded-lg p-3 text-sm space-y-1">
      <div className="flex items-center justify-between"><div className="font-semibold">{e.name}</div>{e.available ? <Badge color="green">ready</Badge> : <Badge color="amber">not ready</Badge>}</div>
      <div className="text-xs text-slate-500">{e.runs} · download: {e.download}</div>
      <div className="text-xs"><b>Languages:</b> {e.languages}</div>
      <div className="text-xs"><b>Licence:</b> {e.license}</div>
      <div className="text-xs text-slate-500">Status: {e.detail}</div>
      {children}
    </div>
  )
}

function useAudioPreview() {
  const toast = useToast()
  const [url, setUrl] = useState(null)
  const [busy, setBusy] = useState(null)
  const play = async (key, fn) => {
    setBusy(key)
    try { const res = await fn(); setUrl(URL.createObjectURL(await res.blob())) } catch (e) { toast(e.message, 'error') } finally { setBusy(null) }
  }
  return { url, busy, play }
}

function VoicesTab({ voices }) {
  const toast = useToast()
  const d = voices.data
  const [dl, setDl] = useState(null)
  const [accept, setAccept] = useState(false)
  const [jobId, setJobId] = useState(null)
  const job = useJob(jobId, (j) => { toast(j.message, j.status === 'completed' ? 'success' : 'error'); voices.reload() })
  const [lang, setLang] = useState('en')
  const prev = useAudioPreview()
  const eng = Object.fromEntries(d.engines.map((e) => [e.id, e]))
  const shown = d.standard.filter((v) => (lang === 'all' || v.language_family === (lang === 'roman_ur' ? 'en' : lang)) && (v.recommended || v.engine !== 'kokoro' || lang !== 'all'))

  const startDownload = async () => {
    try {
      const r = dl.kind === 'kokoro' ? await api.post('/api/voices/kokoro/install?accept_license=true') : await api.post('/api/voices/piper/download', { voice_id: dl.id, accept_license: true })
      setJobId(r.job_id); setDl(null)
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <div className="space-y-6">
      <Card title="1. Standard voices — engines">
        <div className="grid md:grid-cols-2 xl:grid-cols-4 gap-3">
          <EngineCard e={eng.piper}><div className="text-xs">{eng.piper.voices} voice(s) installed</div></EngineCard>
          <EngineCard e={eng.kokoro}>{!eng.kokoro.model_installed && <button className="btn-secondary py-1 mt-1" disabled={!eng.kokoro.package} onClick={() => { setDl({ kind: 'kokoro', name: 'Kokoro-82M voices', size_mb: 120, license: 'Model weights Apache-2.0; phonemes by espeak-ng (GPL-3.0)' }); setAccept(false) }}><Download className="w-4 h-4" />Install Kokoro (~120 MB)</button>}</EngineCard>
          <EngineCard e={eng.windows} />
          <EngineCard e={eng.profile}>{!eng.profile.available && <div className="text-xs text-slate-500">Optional: <code>install_voice_cloning.bat</code>, or use the cloud notebook.</div>}</EngineCard>
        </div>
        {job && <div className="mt-3"><JobCard job={job} compact /></div>}
      </Card>
      <Card title="Standard voices" actions={<select className="input w-44" value={lang} onChange={(e) => setLang(e.target.value)}><option value="all">All languages</option>{Object.entries(LANG_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}>
        {lang === 'ur' && <div className="mb-3"><Alert type="warning">No local standard voice speaks Urdu unless Windows has an Urdu voice installed. Urdu narration is available through the cloud notebook (Meta MMS-TTS, CC-BY-NC-4.0).</Alert></div>}
        {lang === 'roman_ur' && <div className="mb-3"><Alert type="info">Roman Urdu is read by English voices with a pronunciation lexicon (Generate narration tab). Pronunciation is approximate.</Alert></div>}
        {shown.length === 0 ? <p className="muted">No installed voices for this language yet.</p> : (
          <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-2">
            {shown.map((v) => (
              <div key={v.id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-2.5 flex items-center justify-between gap-2 text-sm">
                <div className="min-w-0"><div className="font-medium truncate">{v.name}</div><div className="text-xs text-slate-500">{v.engine} · {v.language_name}{v.gender ? ` · ${v.gender}` : ''}{v.size_mb ? ` · ${v.size_mb} MB` : ''}</div></div>
                <div className="flex shrink-0">
                  <button className="btn-secondary py-1" disabled={prev.busy === v.id} onClick={() => prev.play(v.id, () => api.raw('POST', '/api/voices/preview', { voice_id: v.id, language: v.language_family === 'hi' ? 'hi' : 'en' }))}><Play className="w-4 h-4" />{prev.busy === v.id ? '…' : ''}</button>
                  {v.engine === 'piper' && <button className="btn-ghost py-1 text-red-600" title="Delete voice" onClick={async () => { if (window.confirm(`Delete ${v.name}?`)) { await api.del(`/api/voices/standard/${encodeURIComponent(v.id)}`); voices.reload() } }}><Trash2 className="w-4 h-4" /></button>}
                </div>
              </div>
            ))}
          </div>
        )}
        {prev.url && <audio className="mt-3 w-full" src={prev.url} controls autoPlay />}
        <h3 className="font-medium mt-6 mb-2">Download Piper voices</h3>
        <div className="grid md:grid-cols-2 gap-2">
          {d.piper_catalog.map((c) => (
            <div key={c.id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-2.5 flex items-center justify-between text-sm">
              <div><div className="font-medium">{c.name}</div><div className="text-xs text-slate-500">{c.id} · ~{c.size_mb} MB</div></div>
              {c.installed ? <Badge color="green">installed</Badge> : <button className="btn-secondary py-1" onClick={() => { setDl({ kind: 'piper', ...c }); setAccept(false) }}><Download className="w-4 h-4" />Download</button>}
            </div>
          ))}
        </div>
      </Card>
      <Profiles voices={voices} />
      <Modal open={!!dl} onClose={() => setDl(null)} title={`Download ${dl?.name || dl?.id}`}
        footer={<><button className="btn-secondary" onClick={() => setDl(null)}>Cancel</button><button className="btn-primary" disabled={!accept} onClick={startDownload}><Download className="w-4 h-4" />Download</button></>}>
        <div className="space-y-2 text-sm">
          <p><b>Size:</b> about {dl?.size_mb} MB, stored in <code>{d.voices_dir}</code> (data drive).</p>
          <p><b>Licence:</b> {dl?.license}</p>
          <p>Needs internet once; narration then works offline.</p>
          <label className="flex items-center gap-2"><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} />I have read the licence and want to download.</label>
        </div>
      </Modal>
    </div>
  )
}

function Profiles({ voices }) {
  const toast = useToast()
  const profiles = voices.data.profiles
  const cloneReady = voices.data.engines.find((e) => e.id === 'profile')?.available
  const prev = useAudioPreview()
  const [consent, setConsent] = useState(null)
  const [replace, setReplace] = useState(null)
  const patch = async (p, body) => { try { await api.patch(`/api/voice-profiles/${p.id}`, body); voices.reload() } catch (e) { toast(e.message, 'error') } }
  const del = async (p) => {
    if (!window.confirm(`Permanently delete the voice profile "${p.name}" and its voice sample? This cannot be undone.`)) return
    try { await api.del(`/api/voice-profiles/${p.id}`); toast('Profile and voice sample deleted', 'success'); voices.reload() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Card title="2. My voice profiles">
      {!profiles.length ? <Empty icon={UserRound} title="No personal voice profiles">Create one in the "Create voice profile" tab. Only your own voice, or a voice you have explicit permission to use.</Empty> : (
        <div className="space-y-3">
          {!cloneReady && <Alert type="info">Personal voices are generated by a cloning model that is not installed on this laptop. Use them through the cloud notebook (Rendering Center → Cloud), or install the optional local add-on with <code>install_voice_cloning.bat</code> (≈3 GB, CPU, slow).</Alert>}
          {profiles.map((p) => (
            <div key={p.id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-3 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="font-semibold">{p.name} <Badge color="blue">{LANG_LABELS[p.language]}</Badge> <Badge color={p.quality.verdict === 'good' ? 'green' : 'amber'}>sample {p.quality.verdict} ({p.quality.score}/100)</Badge></div>
                  <div className="text-xs text-slate-500">Speaker: {p.speaker_name} · consent: {p.consent_type === 'self' ? 'own voice' : 'authorised by the speaker'} · {fmtDate(p.consent_at)} · {p.quality.duration}s sample</div>
                </div>
                <div className="flex flex-wrap gap-1">
                  <button className="btn-secondary py-1" onClick={() => prev.play(`s${p.id}`, () => api.raw('GET', `/api/voice-profiles/${p.id}/sample`))}><FileAudio className="w-4 h-4" />Sample</button>
                  <button className="btn-secondary py-1" disabled={prev.busy === p.id} onClick={() => prev.play(p.id, () => api.raw('POST', `/api/voice-profiles/${p.id}/preview`))}><Play className="w-4 h-4" />{prev.busy === p.id ? 'Generating…' : 'Preview cloned voice'}</button>
                  <button className="btn-secondary py-1" onClick={() => setReplace(p)}><RefreshCw className="w-4 h-4" />Replace sample</button>
                  <button className="btn-secondary py-1" onClick={async () => setConsent(await api.get(`/api/voice-profiles/${p.id}/consent`))}><ShieldCheck className="w-4 h-4" />Consent</button>
                  <button className="btn-ghost py-1 text-red-600" onClick={() => del(p)}><Trash2 className="w-4 h-4" /></button>
                </div>
              </div>
              <div className="flex flex-wrap gap-4 mt-2 text-xs items-center">
                <label className="flex items-center gap-1">Engine:
                  <select className="input py-1 w-auto" value={p.engine} onChange={(e) => patch(p, { engine: e.target.value })}><option value="chatterbox">Chatterbox Multilingual (MIT)</option><option value="xtts">XTTS-v2 (non-commercial)</option></select>
                </label>
                {p.engine === 'xtts' && <label className="flex items-center gap-1"><input type="checkbox" checked={p.xtts_license_accepted} onChange={(e) => patch(p, { xtts_license_accepted: e.target.checked })} />I accept the Coqui Public Model License (non-commercial use only)</label>}
                <label className="flex items-center gap-1"><input type="checkbox" checked={p.allow_cloud} onChange={(e) => patch(p, { allow_cloud: e.target.checked })} />Allow this sample to be included in cloud jobs (asked again at each export)</label>
              </div>
              {p.quality.warnings?.length > 0 && <div className="text-xs text-amber-700 mt-1">{p.quality.warnings.join(' ')}</div>}
            </div>
          ))}
        </div>
      )}
      {prev.url && <audio className="mt-3 w-full" src={prev.url} controls autoPlay />}
      <Modal open={!!consent} onClose={() => setConsent(null)} title="Consent record">
        {consent && <div className="text-sm space-y-1"><p className="italic">"{consent.statement}"</p><p><b>Confirmed by:</b> {consent.confirmed_by}</p><p><b>Date:</b> {fmtDate(consent.timestamp)}</p><p className="break-all text-xs"><b>Sample SHA-256:</b> {consent.sample_sha256}</p></div>}
      </Modal>
      <ReplaceSample profile={replace} onClose={() => { setReplace(null); voices.reload() }} />
    </Card>
  )
}

function ReplaceSample({ profile, onClose }) {
  const toast = useToast()
  const [file, setFile] = useState(null)
  const [ok, setOk] = useState(false)
  if (!profile) return null
  const send = async () => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('consent_confirmed', 'true')
    try { const r = await api.upload(`/api/voice-profiles/${profile.id}/sample`, fd); toast(`Sample replaced (quality ${r.quality.score}/100)`, 'success'); onClose() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Modal open onClose={onClose} title={`Replace sample — ${profile.name}`} footer={<><button className="btn-secondary" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!file || !ok} onClick={send}>Replace</button></>}>
      <div className="space-y-3 text-sm">
        <SampleInput onFile={setFile} />
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={ok} onChange={(e) => setOk(e.target.checked)} />The new recording is the voice of {profile.speaker_name}, used with their consent. The old sample will be securely deleted.</label>
      </div>
    </Modal>
  )
}

// ================================================================ 3–6. create profile: upload / record / preview / quality
function Recorder({ onFile }) {
  const [rec, setRec] = useState(null)
  const [secs, setSecs] = useState(0)
  const [err, setErr] = useState(null)
  const timer = useRef()
  const start = async () => {
    setErr(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      const mr = new MediaRecorder(stream)
      const chunks = []
      mr.ondataavailable = (e) => chunks.push(e.data)
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const type = mr.mimeType || 'audio/webm'
        const ext = type.includes('ogg') ? 'ogg' : type.includes('mp4') ? 'm4a' : 'webm'
        onFile(new File([new Blob(chunks, { type })], `recording.${ext}`, { type }))
      }
      mr.start()
      setRec(mr); setSecs(0)
      timer.current = setInterval(() => setSecs((s) => s + 1), 1000)
    } catch (e) { setErr('Microphone not available: ' + e.message) }
  }
  const stop = () => { rec?.stop(); setRec(null); clearInterval(timer.current) }
  useEffect(() => () => clearInterval(timer.current), [])
  return (
    <div className="space-y-2">
      <p className="text-sm text-slate-600 dark:text-slate-400">{READ_ALOUD}</p>
      <div className="flex items-center gap-3">
        {rec ? <button type="button" className="btn-danger" onClick={stop}><Square className="w-4 h-4" />Stop ({secs}s)</button> : <button type="button" className="btn-primary" onClick={start}><Mic className="w-4 h-4" />Record</button>}
        <span className={`text-sm ${secs >= 10 ? 'text-emerald-600' : 'text-slate-500'}`}>{rec ? (secs < 10 ? 'Keep going — at least 10 seconds' : 'Good length. Stop when you finish the paragraph.') : 'Aim for 15–30 seconds in a quiet room.'}</span>
      </div>
      {err && <Alert type="error"><MicOff className="hidden" />{err}</Alert>}
    </div>
  )
}

function QualityReport({ q }) {
  if (!q) return null
  return (
    <div className={`rounded-lg p-3 text-sm ${q.acceptable ? 'bg-emerald-50 dark:bg-emerald-900/20' : 'bg-red-50 dark:bg-red-900/20'}`}>
      <div className="font-medium flex items-center gap-2">{q.acceptable ? <CheckCircle2 className="w-4 h-4 text-emerald-600" /> : <MicOff className="w-4 h-4 text-red-600" />}Sample quality: {q.verdict} ({q.score}/100) · {q.duration}s</div>
      <div className="text-xs mt-1 grid grid-cols-2 sm:grid-cols-4 gap-1">
        <span>Noise floor: {q.noise_floor_dbfs} dBFS</span><span>Signal-to-noise: {q.snr_db} dB</span><span>Clipping: {q.clipping_pct}%</span><span>Speech: {Math.round(q.speech_ratio * 100)}%</span>
      </div>
      {q.warnings.map((w, i) => <div key={i} className="text-xs text-amber-800 dark:text-amber-300 mt-1">⚠ {w}</div>)}
      {!q.acceptable && <div className="text-xs mt-1 font-medium">This sample cannot be used for cloning. Please record again.</div>}
    </div>
  )
}

function SampleInput({ onFile, onQuality }) {
  const toast = useToast()
  const [mode, setMode] = useState('record')
  const [url, setUrl] = useState(null)
  const [q, setQ] = useState(null)
  const [busy, setBusy] = useState(false)
  const got = async (f) => {
    setUrl(URL.createObjectURL(f)); onFile(f); setQ(null); setBusy(true)
    const fd = new FormData()
    fd.append('file', f)
    try { const r = await api.upload('/api/voice-profiles/analyze', fd); setQ(r); onQuality && onQuality(r) } catch (e) { toast(e.message, 'error'); onQuality && onQuality(null) } finally { setBusy(false) }
  }
  return (
    <div className="space-y-3">
      <div className="flex gap-1"><button type="button" className={mode === 'record' ? 'btn-primary py-1' : 'btn-secondary py-1'} onClick={() => setMode('record')}><Mic className="w-4 h-4" />5. Record voice</button><button type="button" className={mode === 'upload' ? 'btn-primary py-1' : 'btn-secondary py-1'} onClick={() => setMode('upload')}><Upload className="w-4 h-4" />4. Upload sample</button></div>
      {mode === 'record' ? <Recorder onFile={got} /> : <input type="file" className="input" accept=".wav,.mp3,.m4a,.ogg,.webm,.flac,audio/*" onChange={(e) => e.target.files[0] && got(e.target.files[0])} />}
      {url && <div><div className="label">6. Voice preview</div><audio src={url} controls className="w-full" /></div>}
      {busy && <Spinner label="Checking duration, noise and clipping…" />}
      <QualityReport q={q} />
    </div>
  )
}

function CreateProfile({ voices, onCreated }) {
  const toast = useToast()
  const [f, setF] = useState({ name: '', language: 'en', speaker_name: '', consent_type: 'self', authorizer_name: '', engine: 'chatterbox' })
  const [file, setFile] = useState(null)
  const [q, setQ] = useState(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const statement = f.consent_type === 'self'
    ? `I, ${f.speaker_name || '[your name]'}, confirm that this recording is my own voice and I consent to EduAnimate AI creating a synthetic voice from it for my educational lectures.`
    : `I, ${f.authorizer_name || '[your name]'}, confirm that ${f.speaker_name || '[speaker]'} has given me explicit permission to use their voice to create a synthetic voice for educational lectures, and I can produce this permission on request.`
  const submit = async () => {
    setBusy(true)
    const fd = new FormData()
    Object.entries(f).forEach(([k, v]) => fd.append(k, v))
    fd.append('consent_confirmed', consent ? 'true' : 'false')
    fd.append('file', file)
    try { await api.upload('/api/voice-profiles', fd); toast('Voice profile created. Your consent has been recorded.', 'success'); onCreated() } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  return (
    <div className="grid lg:grid-cols-2 gap-6">
      <Card title="3. Create voice profile">
        <div className="space-y-3 text-sm">
          <Alert type="warning" title="Consent required">Only clone <b>your own voice</b>, or the voice of someone who has given you <b>explicit permission</b>. Cloning other people without consent is not supported. You can delete the sample and profile at any time.</Alert>
          <div><label className="label">Profile name</label><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. My teaching voice" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div><label className="label">Lecture language</label><select className="input" value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}><option value="en">English</option><option value="hi">Hindi</option><option value="roman_ur">Roman Urdu (approximate)</option><option value="ur" disabled>Urdu — not supported for cloning</option></select></div>
            <div><label className="label">Cloning engine</label><select className="input" value={f.engine} onChange={(e) => setF({ ...f, engine: e.target.value })}><option value="chatterbox">Chatterbox Multilingual — MIT</option><option value="xtts">XTTS-v2 — non-commercial</option></select></div>
          </div>
          <div><label className="label">Whose voice is it?</label>
            <select className="input" value={f.consent_type} onChange={(e) => setF({ ...f, consent_type: e.target.value })}><option value="self">My own voice</option><option value="authorized">Another person who gave me explicit permission</option></select>
          </div>
          <div><label className="label">Speaker's full name</label><input className="input" value={f.speaker_name} onChange={(e) => setF({ ...f, speaker_name: e.target.value })} /></div>
          {f.consent_type === 'authorized' && <div><label className="label">Your name (person who obtained permission)</label><input className="input" value={f.authorizer_name} onChange={(e) => setF({ ...f, authorizer_name: e.target.value })} /></div>}
          <label className="flex items-start gap-2 border border-amber-300 rounded-lg p-3"><input type="checkbox" className="mt-1" checked={consent} onChange={(e) => setConsent(e.target.checked)} /><span>{statement}</span></label>
          <button className="btn-primary" disabled={busy || !file || !q?.acceptable || !consent || !f.name.trim() || !f.speaker_name.trim() || (f.consent_type === 'authorized' && !f.authorizer_name.trim())} onClick={submit}><ShieldCheck className="w-4 h-4" />{busy ? 'Saving…' : 'Create profile'}</button>
          <p className="text-xs text-slate-500">The sample is converted to WAV and stored only on this computer (<code>Voices\profiles</code>, access limited to your Windows user). It is never uploaded unless you include it in a cloud job yourself.</p>
        </div>
      </Card>
      <Card title="4–6. Voice sample">
        <SampleInput onFile={setFile} onQuality={setQ} />
      </Card>
    </div>
  )
}

// ================================================================ 7–10. narration generation
function Generate({ voices }) {
  const { projectId } = useProject()
  return (
    <div className="space-y-4">
      {projectId ? <Narration key={projectId} pid={projectId} voices={voices} /> : <Card><Empty title="Select a project">Choose a project in the selector at the top of the page.</Empty></Card>}
    </div>
  )
}

function Narration({ pid, voices }) {
  const toast = useToast()
  const proj = useApi(`/api/projects/${pid}`)
  const status = useApi(`/api/projects/${pid}/narration`)
  const lang = proj.data?.language || 'en'
  const info = voices.data.languages[lang]
  const fam = lang === 'roman_ur' ? 'en' : lang
  const engines = Object.fromEntries(voices.data.engines.map((e) => [e.id, e]))
  const options = useMemo(() => {
    const std = voices.data.standard.filter((v) => v.language_family === fam)
    const prof = voices.data.profiles.filter((p) => p.language === lang || (lang === 'roman_ur' && p.language === 'en'))
    return { std, prof }
  }, [voices.data, fam, lang])
  const [voiceId, setVoiceId] = useState('')
  const [speed, setSpeed] = useState(1.0)
  const [pause, setPause] = useState(0.25)
  const [silent, setSilent] = useState(false)
  const [ack, setAck] = useState(false)
  const [selected, setSelected] = useState([])
  const [jobId, setJobId] = useState(null)
  const [lex, setLex] = useState(null)
  const job = useJob(jobId, (j) => { toast(j.message, j.status === 'completed' ? 'success' : 'error'); status.reload() })
  const prev = useAudioPreview()
  useEffect(() => { if (!voiceId && options.std.length) setVoiceId(options.std.find((v) => v.engine === 'kokoro' && v.recommended)?.id || options.std[0].id) }, [options]) // eslint-disable-line
  useEffect(() => { if (status.data) setSelected(status.data.filter((c) => c.script_status === 'approved').map((c) => c.chapter_id)) }, [status.data?.length]) // eslint-disable-line

  const start = async (ids, force = false) => {
    if (silent && !window.confirm('Silent Video Mode creates videos WITHOUT spoken narration (subtitles only). Continue?')) return
    try {
      const r = await api.post(`/api/projects/${pid}/narration`, { chapter_ids: ids, voice_id: silent ? null : voiceId, speed, sentence_pause: pause, silent_mode: silent, acknowledge_approximation: ack, force })
      setJobId(r.job_id)
    } catch (e) { toast(e.message, 'error') }
  }
  const merge = async (cid) => { try { const r = await api.post(`/api/projects/${pid}/chapters/${cid}/audio/merge`); toast(`Chapter audio merged (${fmtDuration(r.duration)})`, 'success'); status.reload() } catch (e) { toast(e.message, 'error') } }
  const isProfile = voiceId.startsWith('profile:')
  if (!proj.data || !status.data) return <Spinner />
  const running = job && ['processing', 'pending'].includes(job.status)
  return (
    <div className="space-y-4">
      <Card title={`7. Language: ${info.name}`}>
        <div className="grid md:grid-cols-5 gap-2 text-xs">
          <div><b>Text generation</b><br />local: {info.text_generation.local}<br />cloud: {info.text_generation.cloud}</div>
          <div><b>Speech (TTS)</b> — {info.tts.status}<br />{[...info.tts.local, ...info.tts.cloud].join('; ')}</div>
          <div><b>Voice cloning</b><br />{info.cloning.status}{info.cloning.engines.length ? ': ' + info.cloning.engines.join('; ') : ''}</div>
          <div><b>Pronunciation</b><br />{info.pronunciation}</div>
          <div><b>Script</b><br />{info.script} ({info.direction.toUpperCase()}) — {info.script_handling}</div>
        </div>
        {lang === 'roman_ur' && <div className="mt-3 space-y-2">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />I understand Roman Urdu will be read by an English voice with approximate pronunciation.</label>
          <button className="btn-secondary py-1" onClick={async () => setLex(await api.get('/api/voices/lexicon'))}>Edit pronunciation lexicon</button>
        </div>}
        {lang === 'ur' && !options.std.length && <div className="mt-3"><Alert type="warning">No installed local voice speaks Urdu. EduAnimate will not substitute English. Export a cloud job (Rendering Center → Cloud, voice "MMS Urdu") to generate Urdu narration, or explicitly choose Silent Video Mode.</Alert></div>}
      </Card>
      <Card title="8–10. Voice, speed and audio generation">
        <div className="grid md:grid-cols-3 gap-4">
          <div><label className="label">9. Voice</label>
            <select className="input" value={voiceId} disabled={silent} onChange={(e) => setVoiceId(e.target.value)}>
              {!options.std.length && !options.prof.length && <option value="">No compatible voice installed</option>}
              {options.std.length > 0 && <optgroup label="Standard AI voices">{options.std.map((v) => <option key={v.id} value={v.id}>{v.name} — {v.engine} ({v.language_name}{v.gender ? ', ' + v.gender : ''})</option>)}</optgroup>}
              {options.prof.length > 0 && <optgroup label="My personal voices (consented)">{options.prof.map((p) => <option key={p.id} value={`profile:${p.id}`}>{p.name} — {p.engine}</option>)}</optgroup>}
            </select>
            {isProfile && !engines.profile.available && <p className="text-xs text-amber-700 mt-1">The cloning model is not installed locally. Use the cloud notebook with this profile, or install the add-on.</p>}
            <button className="btn-secondary py-1 mt-2" disabled={!voiceId || silent || prev.busy} onClick={() => prev.play('v', () => isProfile ? api.raw('POST', `/api/voice-profiles/${voiceId.split(':')[1]}/preview`) : api.raw('POST', '/api/voices/preview', { voice_id: voiceId, language: lang, speed, acknowledge_approximation: true }))}><Play className="w-4 h-4" />{prev.busy ? 'Generating…' : 'Preview this voice'}</button>
          </div>
          <div><label className="label">8. Speaking speed: {speed.toFixed(2)}× {speed < 0.95 ? '(slower)' : speed > 1.05 ? '(faster)' : '(normal)'}</label>
            <input type="range" min="0.7" max="1.4" step="0.05" value={speed} onChange={(e) => setSpeed(parseFloat(e.target.value))} className="w-full" disabled={silent} />
            <label className="label mt-2">Pause between sentences: {pause.toFixed(2)} s</label>
            <input type="range" min="0" max="1" step="0.05" value={pause} onChange={(e) => setPause(parseFloat(e.target.value))} className="w-full" disabled={silent} />
          </div>
          <div className="space-y-2">
            <label className="flex items-start gap-2 text-sm border border-slate-200 dark:border-slate-700 rounded-lg p-2"><input type="checkbox" className="mt-1" checked={silent} onChange={(e) => setSilent(e.target.checked)} /><span><b>Silent Video Mode</b> — no speech, subtitles only. Use only if you really want a silent video.</span></label>
            <button className="btn-primary w-full" disabled={!selected.length || running || (!silent && !voiceId) || (lang === 'roman_ur' && !silent && !ack)} onClick={() => start(selected)}><AudioLines className="w-4 h-4" />{silent ? 'Create silent tracks' : 'Generate narration'} ({selected.length})</button>
          </div>
        </div>
        {prev.url && <audio className="mt-3 w-full" src={prev.url} controls autoPlay />}
        {job && <div className="mt-4"><JobCard job={job} onCancel={(id) => api.post(`/api/jobs/${id}/cancel`)} onResume={async (id) => { await api.post(`/api/jobs/${id}/resume`); setJobId(null); setTimeout(() => setJobId(id), 50) }} /></div>}
        <div className="mt-4 space-y-2">
          {status.data.map((c) => (
            <div key={c.chapter_id} className="border border-slate-200 dark:border-slate-800 rounded-lg">
              <div className="flex flex-wrap items-center justify-between gap-2 p-3">
                <label className="flex items-center gap-2 text-sm font-medium">
                  <input type="checkbox" disabled={c.script_status !== 'approved'} checked={selected.includes(c.chapter_id)} onChange={(e) => setSelected(e.target.checked ? [...selected, c.chapter_id] : selected.filter((x) => x !== c.chapter_id))} />{c.title}
                </label>
                <div className="flex items-center gap-2 text-xs">
                  {c.script_status !== 'approved' && <Badge color="amber">script not approved</Badge>}<StatusBadge status={c.status} /><span>{c.total_audio ? fmtDuration(c.total_audio) : ''}</span>
                  <button className="btn-ghost py-1" disabled={c.script_status !== 'approved' || running} title="Regenerate this chapter's narration" onClick={() => start([c.chapter_id], true)}><RefreshCw className="w-4 h-4" /></button>
                </div>
              </div>
              {c.sections.some((s) => s.audio) && (
                <details className="px-3 pb-3"><summary className="text-xs cursor-pointer text-slate-500">Section audio ({c.sections.filter((s) => s.audio).length}/{c.sections.length})</summary>
                  <div className="mt-2 space-y-2">{c.sections.map((s) => s.audio && (
                    <div key={s.section_id} className="flex items-center gap-3 text-xs"><span className="w-48 truncate">{s.title}</span><Badge color={s.engine === 'silent' ? 'amber' : 'green'}>{s.engine}</Badge><span>{fmtDuration(s.duration)} · {s.sentences} sentences</span>{s.engine !== 'silent' && <audio controls preload="none" src={fileUrl(s.audio)} className="h-8" />}</div>
                  ))}</div>
                  <div className="mt-2 flex gap-2"><button className="btn-secondary py-1" onClick={() => merge(c.chapter_id)}>Merge chapter audio</button>{c.merged_audio && <a className="btn-ghost py-1" href={fileUrl(c.merged_audio, true)}><Download className="w-4 h-4" />Chapter WAV</a>}</div>
                </details>
              )}
            </div>
          ))}
        </div>
      </Card>
      <Modal open={!!lex} onClose={() => setLex(null)} title="Roman Urdu pronunciation lexicon" wide
        footer={<button className="btn-primary" onClick={async () => { const obj = {}; lex.split('\n').forEach((l) => { const [a, b] = l.split('='); if (a && b) obj[a.trim()] = b.trim() }); await api.put('/api/voices/lexicon', obj); toast('Lexicon saved', 'success'); setLex(null) }}>Save</button>}>
        {lex !== null && <><p className="text-sm muted mb-2">One entry per line: <code>word = how an English voice should say it</code>. Only the audio changes; your script text stays as written.</p>
          <textarea className="input font-mono text-xs min-h-[300px]" defaultValue={typeof lex === 'string' ? lex : Object.entries(lex).map(([a, b]) => `${a} = ${b}`).join('\n')} onChange={(e) => setLex(e.target.value)} /></>}
      </Modal>
    </div>
  )
}

// ================================================================ 11. audio library
function AudioLibrary() {
  const lib = useApi('/api/audio-library')
  if (!lib.data) return <Spinner />
  if (!lib.data.length) return <Card><Empty icon={Library} title="No narration yet">Generated narration appears here.</Empty></Card>
  return (
    <div className="space-y-4">
      {lib.data.map((p) => (
        <Card key={p.project_id} title={`11. ${p.project_name} (${LANG_LABELS[p.language]})`}>
          {p.chapters.map((c) => (
            <div key={c.chapter_id} className="border-b border-slate-100 dark:border-slate-800 py-2 text-sm">
              <div className="flex flex-wrap justify-between gap-2"><b>{c.title}</b><span className="text-xs text-slate-500">{fmtDuration(c.total)} · {c.voices.join(', ')}</span></div>
              {c.merged_audio ? <audio controls preload="none" className="w-full mt-1" src={fileUrl(c.merged_audio)} /> : (
                <div className="flex flex-wrap gap-2 mt-1">{c.sections.slice(0, 20).map((s, i) => <a key={s.section_id} className="text-xs underline" href={fileUrl(s.audio)} target="_blank" rel="noreferrer">part {i + 1} ({fmtDuration(s.duration)})</a>)}</div>
              )}
            </div>
          ))}
        </Card>
      ))}
    </div>
  )
}
