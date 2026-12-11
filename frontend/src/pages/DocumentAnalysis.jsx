import React, { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowDown, ArrowUp, Combine, FileSearch, Layers, Pencil, RefreshCw, ScanText, Trash2 } from 'lucide-react'
import { api } from '../api'
import { Alert, Badge, Card, Empty, ErrorBox, NeedProject, PageHeader, Spinner, StatusBadge, useApi, useProject, useToast } from '../components/ui'

const TYPE_COLOR = { heading: 'blue', paragraph: 'gray', list_item: 'purple', formula: 'amber', table: 'green' }

function refLabel(r) {
  if (!r) return ''
  return r.page ? `p.${r.page}` : r.slide ? `slide ${r.slide}` : r.line ? `line ${r.line}` : ''
}

export default function DocumentAnalysis() {
  const { projectId } = useProject()
  return <div className="space-y-6"><PageHeader title="Document Analysis" subtitle="Check what was extracted and organise the chapters." icon={FileSearch} /><NeedProject><Inner key={projectId} pid={projectId} /></NeedProject></div>
}

function Inner({ pid }) {
  const [sp] = useSearchParams()
  const toast = useToast()
  const nav = useNavigate()
  const proj = useApi(`/api/projects/${pid}`)
  const [docId, setDocId] = useState(sp.get('doc'))
  const docs = proj.data?.documents_list || []
  useEffect(() => { if (!docId && docs.length) setDocId(docs[0].id) }, [docs.length]) // eslint-disable-line
  const ana = useApi(docId && docs.find((d) => d.id === docId) ? `/api/documents/${docId}/analysis` : null, [docId])
  const [filter, setFilter] = useState('all')
  const [editing, setEditing] = useState(null)

  if (proj.loading && !proj.data) return <Spinner />
  if (proj.error) return <ErrorBox error={proj.error} onRetry={proj.reload} />
  const chapters = proj.data.chapters_list

  const act = async (fn, ok) => {
    try { await fn(); if (ok) toast(ok, 'success'); proj.reload() } catch (e) { toast(e.message, 'error') }
  }
  const detect = () => act(async () => {
    const hasScripts = chapters.some((c) => c.script_status !== 'none')
    if (hasScripts && !window.confirm('Rebuilding chapters will discard existing scripts. Continue?')) return
    await api.post(`/api/projects/${pid}/chapters/detect?replace=true`)
  }, 'Chapters rebuilt from documents')

  const blocks = (ana.data?.blocks || []).filter((b) => filter === 'all' || b.type === filter)
  const doc = ana.data?.document

  return (
    <div className="grid xl:grid-cols-5 gap-6">
      <div className="xl:col-span-3 space-y-4">
        <Card title="Extracted content" actions={docs.length > 0 && (
          <select className="input w-64" value={docId || ''} onChange={(e) => setDocId(e.target.value)}>{docs.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}</select>)}>
          {docs.length === 0 ? <Empty title="No documents in this project" action={<button className="btn-primary" onClick={() => nav('/new')}>Upload</button>} /> : !ana.data ? <Spinner /> : (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2 items-center text-sm">
                <StatusBadge status={doc.status} /><Badge>{doc.file_type.toUpperCase()}</Badge><span>{doc.page_count} pages</span>·<span>{doc.stats.words} words</span>·
                {['heading', 'paragraph', 'list_item', 'formula', 'table'].map((t) => <span key={t}>{doc.stats[t] || 0} {t.replace('_', ' ')}s</span>)}
              </div>
              {doc.failed_pages.length > 0 && (
                <Alert type="warning" title="Some pages/slides could not be extracted">
                  <ul className="list-disc list-inside">{doc.failed_pages.map((f, i) => <li key={i}>{f.page ? `Page ${f.page}` : `Slide ${f.slide}`}: {f.reason}</li>)}</ul>
                  {doc.file_type === 'pdf' && (ana.data.ocr_available
                    ? <button className="btn-secondary mt-2" onClick={() => act(() => api.post(`/api/documents/${docId}/reextract?ocr=true`).then(() => ana.reload()), 'Re-extracted with OCR')}><ScanText className="w-4 h-4" />Re-extract with OCR</button>
                    : <div className="mt-1">Tesseract OCR is not installed, so scanned pages cannot be read. See Help → OCR.</div>)}
                </Alert>
              )}
              {doc.warnings.map((w, i) => <Alert key={i} type="info">{w}</Alert>)}
              <div className="flex gap-1 flex-wrap">{['all', 'heading', 'paragraph', 'list_item', 'formula', 'table'].map((t) => <button key={t} className={filter === t ? 'btn-primary py-1' : 'btn-secondary py-1'} onClick={() => setFilter(t)}>{t.replace('_', ' ')}</button>)}</div>
              <div className="max-h-[60vh] overflow-auto space-y-2 pr-1">
                {blocks.map((b) => (
                  <div key={b.block_id} className="border border-slate-100 dark:border-slate-800 rounded-lg p-2.5 text-sm">
                    <div className="flex gap-2 mb-1"><Badge color={TYPE_COLOR[b.type]}>{b.type.replace('_', ' ')}{b.level ? ` H${b.level}` : ''}</Badge><span className="text-xs text-slate-500">{refLabel(b.ref)}</span></div>
                    {b.type === 'table' ? (
                      <table className="text-xs border border-slate-200 dark:border-slate-700"><tbody>{b.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="border border-slate-200 dark:border-slate-700 px-2 py-0.5">{c}</td>)}</tr>)}</tbody></table>
                    ) : <div className={b.type === 'heading' ? 'font-semibold' : b.type === 'formula' ? 'font-mono' : ''}>{b.text}</div>}
                  </div>
                ))}
              </div>
            </div>
          )}
        </Card>
      </div>
      <div className="xl:col-span-2 space-y-4">
        <Card title={`Chapters (${chapters.length})`} actions={<button className="btn-secondary py-1" onClick={detect} disabled={!docs.length}><RefreshCw className="w-4 h-4" />{chapters.length ? 'Rebuild' : 'Detect'}</button>}>
          {chapters.length === 0 ? <Empty icon={Layers} title="No chapters yet">Click Detect to organise the documents into chapters using their headings.</Empty> : (
            <ul className="space-y-2">
              {chapters.map((c, i) => (
                <li key={c.id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-3">
                  {editing === c.id ? (
                    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const t = e.target.title.value; act(() => api.patch(`/api/projects/${pid}/chapters/${c.id}`, { title: t }), 'Renamed'); setEditing(null) }}>
                      <input name="title" className="input" defaultValue={c.title} autoFocus /><button className="btn-primary">Save</button>
                    </form>
                  ) : (
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-medium text-sm">{i + 1}. {c.title}</div>
                        <div className="text-xs text-slate-500">{c.word_count} words · {c.source_references.slice(0, 4).map(refLabel).filter(Boolean).join(', ')}{c.source_references.length > 4 ? '…' : ''}</div>
                        <div className="mt-1"><StatusBadge status={c.script_status} /></div>
                      </div>
                      <div className="flex shrink-0">
                        <button className="btn-ghost p-1.5" title="Rename" onClick={() => setEditing(c.id)}><Pencil className="w-4 h-4" /></button>
                        <button className="btn-ghost p-1.5" title="Move up" disabled={i === 0} onClick={() => act(() => api.patch(`/api/projects/${pid}/chapters/${c.id}`, { order: i - 1 }))}><ArrowUp className="w-4 h-4" /></button>
                        <button className="btn-ghost p-1.5" title="Move down" disabled={i === chapters.length - 1} onClick={() => act(() => api.patch(`/api/projects/${pid}/chapters/${c.id}`, { order: i + 1 }))}><ArrowDown className="w-4 h-4" /></button>
                        <button className="btn-ghost p-1.5" title="Merge with next chapter" disabled={i === chapters.length - 1} onClick={() => window.confirm('Merge this chapter with the next one? Its script will need to be regenerated.') && act(() => api.post(`/api/projects/${pid}/chapters/${c.id}/merge-next`), 'Chapters merged')}><Combine className="w-4 h-4" /></button>
                        <button className="btn-ghost p-1.5 text-red-600" title="Delete chapter" onClick={() => window.confirm(`Delete chapter "${c.title}"? The source document is not affected.`) && act(() => api.del(`/api/projects/${pid}/chapters/${c.id}`), 'Chapter deleted')}><Trash2 className="w-4 h-4" /></button>
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {chapters.length > 0 && <button className="btn-primary w-full mt-4" onClick={() => nav('/script')}>Next: create lecture scripts →</button>}
        </Card>
      </div>
    </div>
  )
}
