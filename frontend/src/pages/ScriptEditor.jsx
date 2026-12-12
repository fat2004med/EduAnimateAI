import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ArrowDown, ArrowUp, BadgeCheck, Copy, Eye, Lightbulb, PenSquare, Plus, RefreshCw, Save, Trash2, Undo2, Wand2,
} from 'lucide-react'
import { api, estimateSeconds, fmtDuration } from '../api'
import { Alert, Badge, Card, Empty, ErrorBox, Modal, NeedProject, PageHeader, Spinner, StatusBadge, useApi, useProject, useToast } from '../components/ui'

const TEMPLATES = ['bullets', 'concept_map', 'definition', 'formula', 'worked_example', 'flowchart', 'bar_chart', 'classroom', 'neural_network', 'array', 'summary', 'quiz', 'title']
const ORIGIN = { source: ['green', 'From source'], supplementary: ['purple', 'Supplementary'], mixed: ['blue', 'Source + added'] }

function refLabel(r) {
  return r.page ? `${r.document} p.${r.page}` : r.slide ? `${r.document} slide ${r.slide}` : r.line ? `${r.document} line ${r.line}` : r.document
}

export default function ScriptEditor() {
  const { projectId } = useProject()
  return <div className="space-y-6"><PageHeader title="Lecture Script Editor" subtitle="Review, edit and approve each chapter's narration before generating audio." icon={PenSquare} /><NeedProject><Inner key={projectId} pid={projectId} /></NeedProject></div>
}

function Inner({ pid }) {
  const toast = useToast()
  const nav = useNavigate()
  const chs = useApi(`/api/projects/${pid}/chapters`)
  const settings = useApi('/api/settings')
  const wpm = settings.data?.settings?.speaking_wpm || 140
  const [cid, setCid] = useState(null)
  const [script, setScript] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState(false)
  const [showJson, setShowJson] = useState(false)

  useEffect(() => { if (!cid && chs.data?.length) setCid(chs.data[0].id) }, [chs.data]) // eslint-disable-line
  useEffect(() => {
    if (!cid) return
    setScript(null)
    setDirty(false)
    api.get(`/api/projects/${pid}/chapters/${cid}/script`).then(setScript).catch(() => setScript(false))
  }, [cid, pid])

  const chapter = chs.data?.find((c) => c.id === cid)
  const total = useMemo(() => (script ? script.sections.reduce((a, s) => a + estimateSeconds(s.narration, wpm), 0) : 0), [script, wpm])

  const run = async (fn, ok) => {
    setBusy(true)
    try { const r = await fn(); if (ok) toast(ok, 'success'); return r } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const guardDirty = () => !dirty || window.confirm('You have unsaved changes. Discard them?')

  const generateAll = () => run(async () => {
    const r = await api.post(`/api/projects/${pid}/scripts/generate`)
    chs.reload()
    if (cid) setScript(await api.get(`/api/projects/${pid}/chapters/${cid}/script`))
    setDirty(false)
    return r
  }, 'Scripts generated (approved scripts were kept)')
  const regenerate = () => guardDirty() && window.confirm('Regenerate this chapter? Your edits in it will be replaced.') && run(async () => {
    setScript(await api.post(`/api/projects/${pid}/chapters/${cid}/script/generate`)); setDirty(false); chs.reload()
  }, 'Chapter regenerated')
  const save = () => run(async () => {
    const r = await api.put(`/api/projects/${pid}/chapters/${cid}/script`, script)
    setScript(r); setDirty(false); chs.reload()
  }, 'Saved')
  const approve = (yes) => run(async () => {
    if (dirty) { const r = await api.put(`/api/projects/${pid}/chapters/${cid}/script`, script); setScript(r) }
    const r = await api.post(`/api/projects/${pid}/chapters/${cid}/script/approve?approved=${yes}`)
    setScript(r); setDirty(false); chs.reload()
  }, yes ? 'Script approved — ready for narration' : 'Script returned to draft')
  const op = (op, section_id) => run(async () => {
    if (dirty) await api.put(`/api/projects/${pid}/chapters/${cid}/script`, script)
    const r = await api.post(`/api/projects/${pid}/chapters/${cid}/script/section`, { op, section_id })
    setScript(r); setDirty(false); chs.reload()
  })

  const update = (i, patch) => {
    const s = { ...script, sections: script.sections.map((x, k) => (k === i ? { ...x, ...patch } : x)) }
    setScript(s)
    setDirty(true)
  }

  if (chs.loading && !chs.data) return <Spinner />
  if (chs.error) return <ErrorBox error={chs.error} onRetry={chs.reload} />
  if (!chs.data.length) return <Card><Empty title="No chapters yet" action={<button className="btn-primary" onClick={() => nav('/analysis')}>Go to Document Analysis</button>}>Upload documents and detect chapters first.</Empty></Card>

  const approvedCount = chs.data.filter((c) => c.script_status === 'approved').length
  return (
    <div className="grid lg:grid-cols-4 gap-6">
      <div className="space-y-4">
        <Card title="Chapters" bodyClass="p-2">
          <ul className="space-y-1">
            {chs.data.map((c, i) => (
              <li key={c.id}>
                <button onClick={() => guardDirty() && setCid(c.id)} className={`w-full text-left rounded-lg px-3 py-2 text-sm ${c.id === cid ? 'bg-brand-50 dark:bg-brand-900/30' : 'hover:bg-slate-50 dark:hover:bg-slate-800'}`}>
                  <div className="font-medium">{i + 1}. {c.title}</div>
                  <div className="flex items-center gap-2 mt-1"><StatusBadge status={c.script_status} /><span className="text-xs text-slate-500">{c.estimated_duration ? fmtDuration(c.estimated_duration) : ''}</span></div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <div className="text-sm space-y-2">
            <div>{approvedCount}/{chs.data.length} chapters approved</div>
            <button className="btn-primary w-full" disabled={busy} onClick={generateAll}><Wand2 className="w-4 h-4" />Generate all scripts</button>
            <p className="text-xs text-slate-500">Local mode uses rule-based templates (no AI model needed). For AI-written explanations, export a cloud job from the Rendering Center.</p>
            {approvedCount > 0 && <button className="btn-secondary w-full" onClick={() => nav('/voice')}>Next: narration →</button>}
          </div>
        </Card>
      </div>
      <div className="lg:col-span-3 space-y-4">
        {script === null ? <Spinner /> : script === false ? (
          <Card><Empty icon={Wand2} title={`No script for "${chapter?.title}"`} action={<button className="btn-primary" disabled={busy} onClick={regenerate}><Wand2 className="w-4 h-4" />Generate this chapter</button>}>Generate a structured beginner-friendly script from the chapter's source text.</Empty></Card>
        ) : (
          <>
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="font-semibold text-lg">{script.chapter_title}</div>
                  <div className="text-sm text-slate-500 flex flex-wrap gap-2 items-center mt-1">
                    <StatusBadge status={script.status} />{dirty && <Badge color="amber">unsaved changes</Badge>}
                    <span>{script.sections.length} sections</span>·<span>≈ {fmtDuration(total)} speaking time at {wpm} wpm</span>·<span>generator: {script.generator}</span>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className="btn-secondary" onClick={() => setPreview(true)}><Eye className="w-4 h-4" />Preview narration</button>
                  <button className="btn-secondary" onClick={() => setShowJson(true)}>JSON</button>
                  <button className="btn-secondary" disabled={busy} onClick={regenerate}><RefreshCw className="w-4 h-4" />Regenerate</button>
                  <button className="btn-secondary" disabled={busy || !dirty} onClick={save}><Save className="w-4 h-4" />Save</button>
                  {script.status === 'approved'
                    ? <button className="btn-secondary" disabled={busy} onClick={() => approve(false)}><Undo2 className="w-4 h-4" />Back to draft</button>
                    : <button className="btn-primary" disabled={busy} onClick={() => approve(true)}><BadgeCheck className="w-4 h-4" />Approve script</button>}
                </div>
              </div>
              {script.notes?.length > 0 && <div className="mt-3 space-y-1">{script.notes.map((n, i) => <Alert key={i} type="info">{n}</Alert>)}</div>}
              {script.status === 'approved' && <div className="mt-3"><Alert type="success">Approved. Editing a section moves the script back to draft until you approve it again.</Alert></div>}
            </Card>
            {script.sections.map((s, i) => (
              <Card key={s.section_id} bodyClass="p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge color="blue">{i + 1}. {s.kind.replace(/_/g, ' ')}</Badge>
                    <Badge color={ORIGIN[s.origin][0]} title="Where this content comes from">{ORIGIN[s.origin][1]}</Badge>
                    {s.needs_review && <Badge color="amber" title="Some information could not be found in the source">needs review</Badge>}
                    <span className="text-xs text-slate-500">≈ {fmtDuration(estimateSeconds(s.narration, wpm))}</span>
                  </div>
                  <div className="flex">
                    <button className="btn-ghost p-1.5" title="Simplify wording (split long sentences)" onClick={() => op('simplify', s.section_id)}><Lightbulb className="w-4 h-4" /></button>
                    <button className="btn-ghost p-1.5" title="Add an example after this section" onClick={() => op('add_example', s.section_id)}><Plus className="w-4 h-4" /></button>
                    <button className="btn-ghost p-1.5" title="Duplicate" onClick={() => op('duplicate', s.section_id)}><Copy className="w-4 h-4" /></button>
                    <button className="btn-ghost p-1.5" title="Move up" disabled={i === 0} onClick={() => op('move_up', s.section_id)}><ArrowUp className="w-4 h-4" /></button>
                    <button className="btn-ghost p-1.5" title="Move down" disabled={i === script.sections.length - 1} onClick={() => op('move_down', s.section_id)}><ArrowDown className="w-4 h-4" /></button>
                    <button className="btn-ghost p-1.5 text-red-600" title="Remove section" onClick={() => window.confirm('Remove this section?') && op('delete', s.section_id)}><Trash2 className="w-4 h-4" /></button>
                  </div>
                </div>
                <div className="grid md:grid-cols-3 gap-3">
                  <div className="md:col-span-2 space-y-2">
                    <input className="input font-medium" value={s.title} onChange={(e) => update(i, { title: e.target.value })} placeholder="Section title" />
                    <textarea className="input min-h-[120px] leading-relaxed" value={s.narration} onChange={(e) => update(i, { narration: e.target.value })} />
                    {s.formula_data && (
                      <div className="text-xs bg-amber-50 dark:bg-amber-900/20 rounded p-2">
                        <b>Formula:</b> <span className="font-mono">{s.formula_data.expression}</span>
                        {s.formula_data.symbols?.length > 0 && <div className="mt-1">{s.formula_data.symbols.map((x) => <span key={x.symbol} className="mr-3"><b>{x.symbol}</b> = {x.meaning || <i className="text-red-600">not in source</i>}</span>)}</div>}
                      </div>
                    )}
                  </div>
                  <div className="space-y-2">
                    <label className="label text-xs">On-screen text (one line each)</label>
                    <textarea className="input text-xs min-h-[90px]" value={s.on_screen_text.join('\n')} onChange={(e) => update(i, { on_screen_text: e.target.value.split('\n') })} />
                    <label className="label text-xs">Visual template</label>
                    <select className="input text-xs" value={s.animation_instructions.template} onChange={(e) => update(i, { animation_instructions: { ...s.animation_instructions, template: e.target.value } })}>
                      {TEMPLATES.map((t) => <option key={t} value={t}>{t.replace('_', ' ')}</option>)}
                    </select>
                    <div className="text-xs text-slate-500"><b>Sources:</b> {s.source_references.length ? s.source_references.map(refLabel).join('; ') : s.origin === 'supplementary' ? 'supplementary (not from the uploaded material)' : '—'}</div>
                  </div>
                </div>
              </Card>
            ))}
            {dirty && <div className="sticky bottom-4 flex justify-end"><button className="btn-primary shadow-lg" onClick={save} disabled={busy}><Save className="w-4 h-4" />Save changes</button></div>}
          </>
        )}
      </div>
      <Modal open={preview} onClose={() => setPreview(false)} title="Narration preview" wide>
        {script && script.sections.map((s, i) => <div key={i} className="mb-4"><div className="text-xs font-semibold text-brand-700 uppercase">{s.title}</div><p className="text-sm leading-relaxed">{s.narration}</p></div>)}
      </Modal>
      <Modal open={showJson} onClose={() => setShowJson(false)} title="Structured script JSON (validated on save)" wide>
        <pre className="text-xs whitespace-pre-wrap">{script && JSON.stringify(script, null, 2)}</pre>
      </Modal>
    </div>
  )
}
