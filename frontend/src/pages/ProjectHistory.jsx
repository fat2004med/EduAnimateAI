import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Archive, FolderOpen, History, Trash2 } from 'lucide-react'
import { api, fmtDate, fmtDuration, LANG_LABELS } from '../api'
import { Card, Empty, ErrorBox, Modal, PageHeader, Spinner, StatusBadge, useApi, useProject, useToast } from '../components/ui'

export default function ProjectHistory() {
  const projects = useApi('/api/projects')
  const activity = useApi('/api/activity?limit=80')
  const { setProjectId } = useProject()
  const nav = useNavigate()
  const toast = useToast()
  const [del, setDel] = useState(null)
  const [confirmName, setConfirmName] = useState('')
  const [delFiles, setDelFiles] = useState(false)

  const backup = async (p) => {
    try { const r = await api.post(`/api/projects/${p.id}/backup`); toast(`Backup saved: ${r.backup} (${r.size_mb} MB)`, 'success'); activity.reload() } catch (e) { toast(e.message, 'error') }
  }
  const remove = async () => {
    try {
      const r = await api.del(`/api/projects/${del.id}?confirm=${encodeURIComponent(confirmName)}&delete_files=${delFiles}`)
      toast(`Project deleted${delFiles ? ` (${r.freed_mb} MB freed)` : ' (files kept on disk)'}`, 'success')
      setDel(null); projects.reload(); activity.reload()
    } catch (e) { toast(e.message, 'error') }
  }
  return (
    <div className="space-y-6">
      <PageHeader title="Project History" subtitle="All projects, backups and a log of what happened." icon={History} />
      <Card title="Projects" bodyClass="p-0">
        {projects.loading && !projects.data ? <Spinner /> : projects.error ? <div className="p-4"><ErrorBox error={projects.error} /></div> : !projects.data.length ? <Empty title="No projects yet" /> : (
          <table className="w-full">
            <thead><tr><th className="table-th">Project</th><th className="table-th">Language</th><th className="table-th">Chapters</th><th className="table-th">Length</th><th className="table-th">Status</th><th className="table-th">Created</th><th className="table-th">Updated</th><th className="table-th"></th></tr></thead>
            <tbody>
              {projects.data.map((p) => (
                <tr key={p.id}>
                  <td className="table-td font-medium">{p.name}<div className="text-xs text-slate-500">{p.description}</div></td>
                  <td className="table-td">{LANG_LABELS[p.language]}</td>
                  <td className="table-td">{p.chapters} ({p.scripts_approved} approved, {p.chapters_rendered} rendered)</td>
                  <td className="table-td">{fmtDuration(p.duration)}</td>
                  <td className="table-td"><StatusBadge status={p.status} /></td>
                  <td className="table-td text-xs">{fmtDate(p.created_at)}</td>
                  <td className="table-td text-xs">{fmtDate(p.updated_at)}</td>
                  <td className="table-td whitespace-nowrap">
                    <button className="btn-ghost py-1" title="Open" onClick={() => { setProjectId(p.id); nav('/script') }}><FolderOpen className="w-4 h-4" /></button>
                    <button className="btn-ghost py-1" title="Back up project (documents, extracted text, scripts)" onClick={() => backup(p)}><Archive className="w-4 h-4" /></button>
                    <button className="btn-ghost py-1 text-red-600" title="Delete" onClick={() => { setDel(p); setConfirmName(''); setDelFiles(false) }}><Trash2 className="w-4 h-4" /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title="Activity log" bodyClass="p-0">
        {!activity.data?.length ? <p className="muted p-4">No activity yet.</p> : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800 max-h-[50vh] overflow-auto">
            {activity.data.map((a) => <li key={a.id} className="px-4 py-2 text-sm flex gap-3"><span className="text-xs text-slate-500 w-40 shrink-0">{fmtDate(a.created_at)}</span><span className="text-xs text-slate-500 w-32 shrink-0 truncate">{a.project_name}</span><span>{a.message}</span></li>)}
          </ul>
        )}
      </Card>
      <Modal open={!!del} onClose={() => setDel(null)} title="Delete project"
        footer={<><button className="btn-secondary" onClick={() => setDel(null)}>Cancel</button><button className="btn-danger" disabled={confirmName !== del?.name} onClick={remove}>Delete project</button></>}>
        <div className="space-y-3 text-sm">
          <p>This removes <b>{del?.name}</b> from EduAnimate. Type the project name to confirm:</p>
          <input className="input" value={confirmName} onChange={(e) => setConfirmName(e.target.value)} placeholder={del?.name} />
          <label className="flex items-center gap-2"><input type="checkbox" checked={delFiles} onChange={(e) => setDelFiles(e.target.checked)} />Also permanently delete its files (original documents, audio, videos) from the data drive</label>
          {!delFiles && <p className="text-xs text-slate-500">Files stay on disk in the EduAnimateAI folder if this is unchecked.</p>}
        </div>
      </Modal>
    </div>
  )
}
