import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileSearch, FolderOpen, Trash2 } from 'lucide-react'
import { api, fmtDate } from '../api'
import { Badge, Card, Empty, ErrorBox, Modal, PageHeader, Spinner, StatusBadge, useApi, useProject, useToast } from '../components/ui'

export default function DocumentLibrary() {
  const { data, error, loading, reload } = useApi('/api/documents')
  const [q, setQ] = useState('')
  const [del, setDel] = useState(null)
  const [delFile, setDelFile] = useState(false)
  const toast = useToast()
  const nav = useNavigate()
  const { setProjectId } = useProject()
  const docs = (data || []).filter((d) => !q || (d.filename + d.project_name).toLowerCase().includes(q.toLowerCase()))

  const remove = async () => {
    try {
      await api.del(`/api/documents/${del.id}?delete_file=${delFile}`)
      toast(delFile ? 'Document and original file deleted' : 'Document removed from the project (original file kept on disk)', 'success')
      setDel(null)
      reload()
    } catch (e) { toast(e.message, 'error') }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Document Library" subtitle="All uploaded documents across projects." icon={FolderOpen}
        actions={<input className="input w-64" placeholder="Search documents…" value={q} onChange={(e) => setQ(e.target.value)} />} />
      <ErrorBox error={error} onRetry={reload} />
      <Card bodyClass="p-0">
        {loading ? <Spinner /> : docs.length === 0 ? (
          <Empty icon={FolderOpen} title="No documents" action={<button className="btn-primary" onClick={() => nav('/new')}>Upload documents</button>}>Upload documents on the New Lecture page.</Empty>
        ) : (
          <table className="w-full">
            <thead><tr><th className="table-th">Document</th><th className="table-th">Project</th><th className="table-th">Type</th><th className="table-th">Pages</th><th className="table-th">Words</th><th className="table-th">Status</th><th className="table-th">Uploaded</th><th className="table-th"></th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id}>
                  <td className="table-td font-medium">{d.filename}
                    {d.failed_pages.length > 0 && <div className="text-xs text-amber-700">{d.failed_pages.length} page(s)/slide(s) not extracted</div>}
                  </td>
                  <td className="table-td">{d.project_name}</td>
                  <td className="table-td"><Badge>{d.file_type.toUpperCase()}</Badge></td>
                  <td className="table-td">{d.page_count}</td>
                  <td className="table-td">{d.stats.words ?? '—'}</td>
                  <td className="table-td"><StatusBadge status={d.status} /></td>
                  <td className="table-td text-xs">{fmtDate(d.created_at)}</td>
                  <td className="table-td whitespace-nowrap">
                    <button className="btn-ghost py-1" title="Open analysis" onClick={() => { setProjectId(d.project_id); nav(`/analysis?doc=${d.id}`) }}><FileSearch className="w-4 h-4" /></button>
                    <button className="btn-ghost py-1 text-red-600" title="Remove" onClick={() => { setDel(d); setDelFile(false) }}><Trash2 className="w-4 h-4" /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Modal open={!!del} onClose={() => setDel(null)} title="Remove document"
        footer={<><button className="btn-secondary" onClick={() => setDel(null)}>Cancel</button><button className="btn-danger" onClick={remove}>Remove</button></>}>
        <p className="text-sm">Remove <b>{del?.filename}</b> from its project? Existing chapters and scripts are not changed.</p>
        <label className="flex items-center gap-2 text-sm mt-3"><input type="checkbox" checked={delFile} onChange={(e) => setDelFile(e.target.checked)} />Also permanently delete the original uploaded file from disk</label>
      </Modal>
    </div>
  )
}
