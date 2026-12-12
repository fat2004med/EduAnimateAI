import React, { useEffect, useState } from 'react'
import { Cloud, Download, Film, Play, Upload } from 'lucide-react'
import { api, fileUrl, fmtDuration } from '../api'
import { Alert, Badge, Card, Empty, ErrorBox, JobCard, Modal, NeedProject, PageHeader, Spinner, StatusBadge, useApi, useProject, useToast } from '../components/ui'

export default function RenderingCenter() {
  const { projectId } = useProject()
  const [tab, setTab] = useState('local')
  return (
    <div className="space-y-6">
      <PageHeader title="Rendering Center" subtitle="Render MP4 lectures locally chapter by chapter, or hand heavy work to a free cloud notebook." icon={Film}
        actions={<div className="flex gap-1"><button className={tab === 'local' ? 'btn-primary' : 'btn-secondary'} onClick={() => setTab('local')}><Film className="w-4 h-4" />Local render</button><button className={tab === 'cloud' ? 'btn-primary' : 'btn-secondary'} onClick={() => setTab('cloud')}><Cloud className="w-4 h-4" />Cloud (Colab / Kaggle)</button></div>} />
      <AllJobs />
      <NeedProject>{tab === 'local' ? <Local key={projectId} pid={projectId} /> : <CloudTab key={projectId} pid={projectId} />}</NeedProject>
    </div>
  )
}

function Local({ pid }) {
  const toast = useToast()
  const proj = useApi(`/api/projects/${pid}`, [], { interval: 4000 })
  const [vs, setVs] = useState(null)
  const [sel, setSel] = useState([])
  const [est, setEst] = useState(null)
  const [force, setForce] = useState(false)
  const [silentMode, setSilentMode] = useState(false)
  useEffect(() => {
    if (proj.data && !vs) {
      api.get('/api/settings').then((s) => setVs({ ...s.settings.video, ...(proj.data.settings?.video || {}) }))
      setSel(proj.data.chapters_list.filter((c) => c.script_status === 'approved').map((c) => c.id))
    }
  }, [proj.data]) // eslint-disable-line
  useEffect(() => {
    if (!vs || !sel.length) { setEst(null); return }
    api.post(`/api/projects/${pid}/render/estimate`, { chapter_ids: sel, settings: vs }).then(setEst).catch(() => setEst(null))
  }, [sel, vs, pid])

  const start = async (ignore = false) => {
    try {
      await api.patch(`/api/projects/${pid}`, { settings: { video: vs } })
      if (silentMode && !ignore && !window.confirm('Silent Video Mode: the videos will have NO spoken narration. Continue?')) return
      await api.post(`/api/projects/${pid}/render`, { chapter_ids: sel, settings: vs, combine: true, force, silent_mode: silentMode, ignore_space_warning: ignore })
      toast('Render started. You can keep working; progress is shown below.', 'info')
    } catch (e) {
      if (e.status === 409 && window.confirm(`${e.message}\n\nStart anyway?`)) return start(true)
      toast(e.message, 'error')
    }
  }
  if (proj.loading && !proj.data) return <Spinner />
  if (proj.error) return <ErrorBox error={proj.error} onRetry={proj.reload} />
  const chs = proj.data.chapters_list
  if (!chs.length) return <Card><Empty title="No chapters">Create chapters and approve scripts first.</Empty></Card>
  const set = (k, v) => setVs({ ...vs, [k]: v })
  return (
    <div className="grid lg:grid-cols-3 gap-6">
      <Card title="Video settings">
        {!vs ? <Spinner /> : (
          <div className="space-y-3">
            <div><label className="label">Resolution</label><select className="input" value={vs.resolution} onChange={(e) => set('resolution', e.target.value)}><option value="720p">720p (default, fastest)</option><option value="1080p">1080p (slower, larger)</option></select></div>
            <div><label className="label">Aspect ratio</label><select className="input" value={vs.aspect} onChange={(e) => set('aspect', e.target.value)}><option value="16:9">16:9 landscape</option><option value="9:16">9:16 vertical (mobile)</option></select></div>
            <div><label className="label">Frame rate</label><select className="input" value={vs.fps} onChange={(e) => set('fps', parseInt(e.target.value))}><option value={24}>24 fps</option><option value={25}>25 fps</option><option value={30}>30 fps</option></select></div>
            <div><label className="label">Edge smoothing</label><select className="input" value={vs.supersample} onChange={(e) => set('supersample', parseInt(e.target.value))}><option value={1}>Off (fastest, lowest RAM)</option><option value={2}>2× supersampling (smoother)</option></select></div>
            <div><label className="label">Visual theme</label><select className="input" value={vs.theme} onChange={(e) => set('theme', e.target.value)}><option>whiteboard</option><option>chalkboard</option><option>modern</option></select></div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={vs.title_card} onChange={(e) => set('title_card', e.target.checked)} />Chapter title cards</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />Re-render chapters even if already completed</label>
            <label className="flex items-start gap-2 text-sm border border-amber-300 rounded-lg p-2"><input type="checkbox" className="mt-1" checked={silentMode} onChange={(e) => setSilentMode(e.target.checked)} /><span><b>Silent Video Mode</b> — render without speech (subtitles only). Off by default: normal renders require real narration from Voice Studio.</span></label>
          </div>
        )}
      </Card>
      <div className="lg:col-span-2 space-y-4">
        <Card title="Chapters to render" actions={<button className="btn-primary" disabled={!sel.length} onClick={() => start(false)}><Play className="w-4 h-4" />Start render ({sel.length})</button>}>
          <table className="w-full">
            <thead><tr><th className="table-th"></th><th className="table-th">Chapter</th><th className="table-th">Script</th><th className="table-th">Narration</th><th className="table-th">Video</th><th className="table-th">Length</th><th className="table-th"></th></tr></thead>
            <tbody>
              {chs.map((c) => (
                <tr key={c.id}>
                  <td className="table-td"><input type="checkbox" disabled={c.script_status !== 'approved'} checked={sel.includes(c.id)} onChange={(e) => setSel(e.target.checked ? [...sel, c.id] : sel.filter((x) => x !== c.id))} /></td>
                  <td className="table-td font-medium">{c.title}{c.origin === 'cloud' && <Badge color="purple">cloud</Badge>}</td>
                  <td className="table-td"><StatusBadge status={c.script_status} /></td>
                  <td className="table-td"><StatusBadge status={c.narration_status} /></td>
                  <td className="table-td"><StatusBadge status={c.render_status} /></td>
                  <td className="table-td">{c.duration ? fmtDuration(c.duration) : c.estimated_duration ? `≈ ${fmtDuration(c.estimated_duration)}` : '—'}</td>
                  <td className="table-td">{c.video && <a className="btn-ghost py-1" href={fileUrl(c.video)} target="_blank" rel="noreferrer"><Play className="w-4 h-4" /></a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {chs.some((c) => !['completed', 'silent'].includes(c.narration_status) && sel.includes(c.id)) && <div className="mt-3"><Alert type="warning">Some selected chapters have no narration yet. Rendering requires real spoken narration — generate it in Voice Studio first. (Silent Video Mode is only for videos you deliberately want without speech.)</Alert></div>}
          {est && (
            <div className="mt-4 grid sm:grid-cols-4 gap-3 text-sm">
              <div className="card p-3"><div className="muted">Lecture length</div><div className="font-semibold">≈ {fmtDuration(est.duration_s)}</div></div>
              <div className="card p-3"><div className="muted">Estimated size</div><div className="font-semibold">{est.estimated_size_mb} MB</div></div>
              <div className="card p-3"><div className="muted">Disk needed / free</div><div className="font-semibold">{est.space_needed_gb} / {est.free_gb} GB</div></div>
              <div className="card p-3"><div className="muted">Render time (rough)</div><div className="font-semibold">~{Math.max(1, Math.round(est.render_time_hint_min))} min</div></div>
            </div>
          )}
          {est?.warning && <div className="mt-3"><Alert type="warning">{est.warning}</Alert></div>}
          {proj.data.final_video && <div className="mt-4"><Alert type="success" title="Final lecture ready">All chapters were combined. <a className="underline" href={fileUrl(proj.data.final_video, true)}>Download MP4</a> or open the Video Library.</Alert></div>}
        </Card>
        <ProjectJobs pid={pid} />
      </div>
    </div>
  )
}

function ProjectJobs({ pid }) {
  const jobs = useApi(`/api/jobs?project_id=${pid}`, [], { interval: 1500 })
  const toast = useToast()
  const act = async (url, ok) => { try { await api.post(url); toast(ok, 'info'); jobs.reload() } catch (e) { toast(e.message, 'error') } }
  const list = (jobs.data || []).slice(0, 6)
  return (
    <Card title="Jobs for this project">
      {!list.length ? <p className="muted">No jobs yet.</p> : <div className="space-y-3">{list.map((j) => <JobCard key={j.id} job={j} onCancel={(id) => act(`/api/jobs/${id}/cancel`, 'Cancelling…')} onResume={(id) => act(`/api/jobs/${id}/resume`, 'Resumed from the last checkpoint')} />)}</div>}
    </Card>
  )
}

function AllJobs() {
  const toast = useToast()
  const jobs = useApi('/api/jobs', [], { interval: 5000 })
  const stuck = (jobs.data || []).filter((j) => j.status === 'interrupted')
  if (!stuck.length) return null
  const act = async (url, ok) => { try { await api.post(url); toast(ok, 'info'); jobs.reload() } catch (e) { toast(e.message, 'error') } }
  const names = { narration: 'Narration', render: 'Video render', voice_download: 'Voice download', kokoro_install: 'Kokoro install' }
  return (
    <Card title={`Interrupted jobs (${stuck.length})`}>
      <p className="text-sm muted mb-3">These jobs stopped when the app was closed. <b>Resume</b> continues from the last finished part (nothing finished is redone). <b>Dismiss</b> removes the message if you don't need the job any more — files already created are kept.</p>
      <div className="space-y-2">
        {stuck.map((j) => (
          <div key={j.id} className="flex flex-wrap items-center justify-between gap-2 border border-slate-200 dark:border-slate-800 rounded-lg p-3 text-sm">
            <div><b>{names[j.kind] || j.kind}</b>{j.project_name ? ` — ${j.project_name}` : ''}<div className="text-xs text-slate-500">{Math.round((j.progress || 0) * 100)}% done · {j.message}</div></div>
            <div className="flex gap-2">
              <button className="btn-primary py-1" onClick={() => act(`/api/jobs/${j.id}/resume`, 'Resumed from the last checkpoint')}>Resume</button>
              <button className="btn-secondary py-1" onClick={() => act(`/api/jobs/${j.id}/dismiss`, 'Dismissed')}>Dismiss</button>
            </div>
          </div>
        ))}
      </div>
    </Card>
  )
}

function CloudTab({ pid }) {
  const toast = useToast()
  const exportsList = useApi(`/api/projects/${pid}/cloud/exports`)
  const [confirm, setConfirm] = useState(false)
  const [fonts, setFonts] = useState(false)
  const voices = useApi('/api/voices')
  const [cloudVoice, setCloudVoice] = useState('auto')
  const [profileId, setProfileId] = useState('')
  const [confirmVoice, setConfirmVoice] = useState(false)
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState(null)
  const [file, setFile] = useState(null)
  const [importScripts, setImportScripts] = useState(true)
  const [conflict, setConflict] = useState(null)
  const [result, setResult] = useState(null)

  const doExport = async () => {
    setBusy(true)
    try {
      const body = { confirm_upload_privacy: confirm, include_fonts: fonts, narration_voice: cloudVoice === 'profile' ? `profile:${profileId}` : cloudVoice,
        include_voice_profile: cloudVoice === 'profile' ? profileId : null, confirm_voice_upload: confirmVoice }
      const r = await api.post(`/api/projects/${pid}/cloud/export`, body); setLast(r); exportsList.reload(); toast('Cloud job package created', 'success')
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const doImport = async (overwrite) => {
    setBusy(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('overwrite', overwrite ? 'true' : 'false')
      fd.append('import_scripts', importScripts ? 'true' : 'false')
      const r = await api.upload(`/api/projects/${pid}/cloud/import`, fd)
      if (r.status === 'confirm_overwrite') setConflict(r)
      else { setResult(r); setConflict(null); toast(`Imported ${r.chapters.length} chapter(s)`, 'success'); exportsList.reload() }
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  return (
    <div className="grid lg:grid-cols-2 gap-6">
      <Card title="1. Export a cloud job">
        <div className="space-y-3 text-sm">
          <p>Creates a ZIP with the extracted text, chapter scripts, source references and scene settings. Upload it to the <b>eduanimate_colab.ipynb</b> or <b>eduanimate_kaggle.ipynb</b> notebook (in the <code>cloud</code> folder) to generate AI-written scripts, neural narration and rendered videos on a free GPU/CPU runtime.</p>
          <Alert type="info">No credentials or local file paths are included. A voice sample is included only if you pick a personal voice below and confirm. Nothing is uploaded automatically — you upload the ZIP yourself.</Alert>
          <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />I am allowed to process this material on Google Colab / Kaggle (their privacy terms apply).</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={fonts} onChange={(e) => setFonts(e.target.checked)} />Include the fonts used locally (for identical text rendering)</label>
          <div><label className="label">Narration voice in the cloud</label>
            <select className="input" value={cloudVoice} onChange={(e) => setCloudVoice(e.target.value)}>
              <option value="auto">Automatic (Kokoro for English/Hindi, MMS-TTS for Urdu)</option>
              <option value="kokoro:af_heart">Kokoro — Heart (US English, female)</option>
              <option value="kokoro:am_michael">Kokoro — Michael (US English, male)</option>
              <option value="kokoro:bf_emma">Kokoro — Emma (UK English, female)</option>
              <option value="kokoro:hf_alpha">Kokoro — Alpha (Hindi, female)</option>
              <option value="kokoro:hm_omega">Kokoro — Omega (Hindi, male)</option>
              <option value="mms">Meta MMS-TTS (English / Hindi / Urdu; non-commercial licence)</option>
              <option value="profile" disabled={!voices.data?.profiles?.length}>My personal voice (cloned, consented)</option>
              <option value="silent">Silent Video Mode (no speech)</option>
            </select>
          </div>
          {cloudVoice === 'profile' && (
            <div className="space-y-2 border border-amber-300 rounded-lg p-3">
              <select className="input" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                <option value="">Select a voice profile…</option>
                {(voices.data?.profiles || []).map((p) => <option key={p.id} value={p.id} disabled={!p.allow_cloud}>{p.name}{p.allow_cloud ? '' : ' (cloud not allowed — enable in Voice Studio)'}</option>)}
              </select>
              <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={confirmVoice} onChange={(e) => setConfirmVoice(e.target.checked)} />I explicitly allow this voice sample (and its consent record) to be included in the ZIP and uploaded to Colab/Kaggle by me.</label>
            </div>
          )}
          <button className="btn-primary" disabled={!confirm || busy || (cloudVoice === 'profile' && (!profileId || !confirmVoice))} onClick={doExport}><Cloud className="w-4 h-4" />Create job ZIP</button>
          {last && <Alert type="success" title={`Job ${last.job_id} (${last.size_mb} MB)`}>Saved to <code className="break-all">{last.absolute_path}</code>. <a className="underline" href={fileUrl(last.path, true)}>Download</a></Alert>}
          {exportsList.data?.filter((x) => x.name).length > 0 && (
            <div><div className="font-medium mt-2 mb-1">Previous exports</div>
              <ul className="space-y-1">{exportsList.data.filter((x) => x.name).slice(0, 5).map((x) => <li key={x.name} className="flex justify-between text-xs"><span className="truncate">{x.name}</span><a className="btn-ghost py-0.5" href={fileUrl(x.path, true)}><Download className="w-3.5 h-3.5" /></a></li>)}</ul>
            </div>
          )}
        </div>
      </Card>
      <Card title="2. Import cloud results">
        <div className="space-y-3 text-sm">
          <p>When the notebook finishes, download <code>job_…_result.zip</code> and import it here. Every file is validated (project ID, chapter IDs, manifest, file types, no executables or unsafe paths) before anything is copied.</p>
          <input type="file" accept=".zip" className="input" onChange={(e) => { setFile(e.target.files[0]); setConflict(null); setResult(null) }} />
          <label className="flex items-center gap-2"><input type="checkbox" checked={importScripts} onChange={(e) => setImportScripts(e.target.checked)} />Import AI-generated scripts (as drafts for review)</label>
          <button className="btn-primary" disabled={!file || busy} onClick={() => doImport(false)}><Upload className="w-4 h-4" />Validate & import</button>
          {result && <Alert type="success" title="Import complete">{result.chapters.length} chapter(s){result.final ? ' and the final lecture' : ''} imported. Original package stored in <code>{result.stored_in}</code>.{result.warnings.map((w, i) => <div key={i}>{w}</div>)}</Alert>}
          {exportsList.data?.filter((x) => x.import).length > 0 && <div className="text-xs text-slate-500">Imported results: {exportsList.data.filter((x) => x.import).map((x) => x.job_id).join(', ')}</div>}
        </div>
      </Card>
      <Modal open={!!conflict} onClose={() => setConflict(null)} title="Replace existing files?"
        footer={<><button className="btn-secondary" onClick={() => setConflict(null)}>Cancel</button><button className="btn-danger" onClick={() => doImport(true)}>Replace and import</button></>}>
        <p className="text-sm mb-2">{conflict?.message}</p>
        <ul className="list-disc list-inside text-sm">{conflict?.conflicts.map((c, i) => <li key={i}>{c}</li>)}</ul>
        <p className="text-xs text-slate-500 mt-2">Replaced chapter videos are kept as <code>.previous.mp4</code> until the next import.</p>
      </Modal>
    </div>
  )
}
