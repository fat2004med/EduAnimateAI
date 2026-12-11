import React, { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CheckCircle2, FileUp, Loader2, PlusCircle, Upload, XCircle } from 'lucide-react'
import { api, LANG_LABELS } from '../api'
import { Alert, Card, PageHeader, useProject, useToast } from '../components/ui'

const ACCEPT = '.pdf,.docx,.pptx,.txt'

export default function NewLecture() {
  const toast = useToast()
  const nav = useNavigate()
  const { setProjectId } = useProject()
  const [form, setForm] = useState({ name: '', description: '', language: 'en' })
  const [project, setProject] = useState(null)
  const [files, setFiles] = useState([])
  const [ocr, setOcr] = useState(false)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const input = useRef()

  const create = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const p = await api.post('/api/projects', form)
      setProject(p)
      setProjectId(p.id)
      toast(`Project "${p.name}" created`, 'success')
    } catch (err) { toast(err.message, 'error') } finally { setBusy(false) }
  }

  const addFiles = (list) => {
    const arr = Array.from(list).filter((f) => /\.(pdf|docx|pptx|txt)$/i.test(f.name))
    if (arr.length < list.length) toast('Some files were skipped: only PDF, DOCX, PPTX and TXT are supported.', 'warning')
    setFiles((x) => [...x, ...arr.map((f) => ({ file: f, status: 'waiting', result: null, error: null }))])
  }

  const uploadAll = async () => {
    setBusy(true)
    const next = [...files]
    for (let i = 0; i < next.length; i++) {
      if (next[i].status === 'done') continue
      next[i] = { ...next[i], status: 'uploading' }
      setFiles([...next])
      const fd = new FormData()
      fd.append('file', next[i].file)
      fd.append('ocr', ocr ? 'true' : 'false')
      try {
        const r = await api.upload(`/api/projects/${project.id}/documents`, fd)
        next[i] = { ...next[i], status: 'done', result: r }
      } catch (err) {
        next[i] = { ...next[i], status: 'error', error: err.message }
      }
      setFiles([...next])
    }
    setBusy(false)
    if (next.some((f) => f.status === 'done')) {
      try {
        const ch = await api.post(`/api/projects/${project.id}/chapters/detect?replace=true`)
        toast(`Text extracted and organised into ${ch.length} chapter(s).`, 'success')
      } catch (err) { toast(err.message, 'error') }
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <PageHeader title="New Lecture" subtitle="Create a project and upload your study material." icon={PlusCircle} />
      <Card title="1. Project details">
        {project ? (
          <div className="flex items-center gap-2 text-sm"><CheckCircle2 className="w-5 h-5 text-emerald-600" /> <b>{project.name}</b> · {LANG_LABELS[project.language]}</div>
        ) : (
          <form onSubmit={create} className="grid md:grid-cols-2 gap-4">
            <div className="md:col-span-2"><label className="label">Lecture / project name</label><input className="input" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Physics — Forces and Motion" /></div>
            <div><label className="label">Lecture language</label>
              <select className="input" value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })}>
                {Object.entries(LANG_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <p className="text-xs text-slate-500 mt-1">Local mode adds connecting phrases in this language; source text is kept as written. Full translation is available in Cloud AI mode.</p>
            </div>
            <div><label className="label">Description (optional)</label><input className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></div>
            <div className="md:col-span-2"><button className="btn-primary" disabled={busy || !form.name.trim()}>{busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <PlusCircle className="w-4 h-4" />}Create project</button></div>
          </form>
        )}
      </Card>
      <Card title="2. Upload documents">
        {!project ? <p className="muted">Create the project first.</p> : (
          <div className="space-y-4">
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); addFiles(e.dataTransfer.files) }}
              onClick={() => input.current.click()}
              className={`border-2 border-dashed rounded-xl p-10 text-center cursor-pointer transition ${drag ? 'border-brand-500 bg-brand-50 dark:bg-brand-900/20' : 'border-slate-300 dark:border-slate-700 hover:border-brand-400'}`}>
              <FileUp className="w-10 h-10 mx-auto text-brand-600" />
              <p className="mt-2 font-medium">Drop files here or click to browse</p>
              <p className="muted">PDF, DOCX, PPTX or TXT · files are processed locally and never executed</p>
              <input ref={input} type="file" accept={ACCEPT} multiple className="hidden" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
            </div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ocr} onChange={(e) => setOcr(e.target.checked)} />Use OCR for scanned PDF pages (requires Tesseract; slower)</label>
            {files.length > 0 && (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-lg">
                {files.map((f, i) => (
                  <li key={i} className="p-3 flex items-start gap-3 text-sm">
                    {f.status === 'uploading' ? <Loader2 className="w-5 h-5 animate-spin text-brand-600" /> : f.status === 'done' ? <CheckCircle2 className="w-5 h-5 text-emerald-600" /> : f.status === 'error' ? <XCircle className="w-5 h-5 text-red-600" /> : <Upload className="w-5 h-5 text-slate-400" />}
                    <div className="flex-1">
                      <div className="font-medium">{f.file.name} <span className="text-slate-500 font-normal">({(f.file.size / 1e6).toFixed(2)} MB)</span></div>
                      {f.result && <div className="text-slate-500">{f.result.page_count} page(s) · {f.result.stats.words} words · {f.result.stats.heading || 0} headings · {f.result.stats.formula || 0} formulas · status {f.result.status}</div>}
                      {f.result && f.result.failed_pages.length > 0 && <div className="text-amber-700">Not extracted: {f.result.failed_pages.map((p) => `${p.page ? 'p.' + p.page : 'slide ' + p.slide} (${p.reason})`).join('; ')}</div>}
                      {f.result && f.result.warnings.map((w, k) => <div key={k} className="text-amber-700">{w}</div>)}
                      {f.error && <div className="text-red-600">{f.error}</div>}
                    </div>
                    {f.status === 'waiting' && <button className="btn-ghost py-1" onClick={() => setFiles(files.filter((_, k) => k !== i))}>Remove</button>}
                  </li>
                ))}
              </ul>
            )}
            <div className="flex gap-2">
              <button className="btn-primary" disabled={busy || !files.some((f) => f.status !== 'done')} onClick={uploadAll}>{busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}Upload & extract</button>
              {files.some((f) => f.status === 'done') && <button className="btn-secondary" onClick={() => nav('/analysis')}>Next: review analysis & chapters →</button>}
            </div>
            <Alert type="info">Uploading only reads the text. Nothing is sent to the internet. Cloud processing happens only if you explicitly export a job later.</Alert>
          </div>
        )}
      </Card>
    </div>
  )
}
