import React from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Cloud, FileText, FolderKanban, HardDrive, Loader, PlusCircle, Cpu } from 'lucide-react'
import { fmtDate, fmtDuration, LANG_LABELS } from '../api'
import { Alert, Card, Empty, ErrorBox, PageHeader, Progress, Spinner, Stat, StatusBadge, useApi, useProject } from '../components/ui'

export default function Dashboard() {
  const { data, error, loading, reload } = useApi('/api/dashboard', [], { interval: 5000 })
  const { setProjectId } = useProject()
  const nav = useNavigate()
  if (loading && !data) return <Spinner />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  const st = data.storage
  const usedFrac = st.total_gb ? 1 - st.free_gb / st.total_gb : 0
  return (
    <div className="space-y-6">
      <PageHeader title="Dashboard" subtitle="Turn study material into narrated, animated video lectures — locally on your laptop."
        actions={<Link to="/new" className="btn-primary"><PlusCircle className="w-4 h-4" />New lecture</Link>} />
      {data.interrupted_jobs > 0 && (
        <Alert type="warning" title="Interrupted work found">
          {data.interrupted_jobs} job(s) were interrupted when the app closed. Completed chapters are safe. <Link className="underline font-medium" to="/render">Open the Rendering Center</Link> — the interrupted jobs are listed at the top with <b>Resume</b> and <b>Dismiss</b> buttons.
        </Alert>
      )}
      <div className="grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
        <Stat label="Total projects" value={data.total_projects} icon={FolderKanban} />
        <Stat label="Completed lectures" value={data.completed_lectures} icon={CheckCircle2} />
        <Stat label="Processing" value={data.processing_lectures} icon={Loader} hint="queued or running jobs" />
        <Stat label="Saved documents" value={data.saved_documents} icon={FileText} />
        <Stat label="Free storage" value={st.free_gb != null ? `${st.free_gb} GB` : '—'} icon={HardDrive} hint={`App data: ${st.app_total_mb} MB`} />
        <Stat label="Processing mode" value={data.processing_mode === 'cloud' ? 'Cloud' : 'Local'} icon={data.processing_mode === 'cloud' ? Cloud : Cpu} hint="Cloud is optional (Colab/Kaggle)" />
      </div>
      <div className="grid lg:grid-cols-3 gap-6">
        <Card title="Recent projects" className="lg:col-span-2" bodyClass="p-0">
          {data.recent_projects.length === 0 ? (
            <Empty icon={FolderKanban} title="No projects yet" action={<Link to="/new" className="btn-primary">Create your first lecture</Link>}>
              Upload a PDF, DOCX, PPTX or TXT file and EduAnimate will build a chapter-wise lecture script for you.
            </Empty>
          ) : (
            <table className="w-full">
              <thead><tr><th className="table-th">Project</th><th className="table-th">Language</th><th className="table-th">Progress</th><th className="table-th">Status</th><th className="table-th">Updated</th></tr></thead>
              <tbody>
                {data.recent_projects.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer" onClick={() => { setProjectId(p.id); nav('/script') }}>
                    <td className="table-td font-medium">{p.name}<div className="text-xs text-slate-500">{p.chapters} chapters · {p.documents} docs · {fmtDuration(p.duration)}</div></td>
                    <td className="table-td">{LANG_LABELS[p.language]}</td>
                    <td className="table-td w-40"><Progress value={p.chapters ? p.chapters_rendered / p.chapters : 0} /><div className="text-xs text-slate-500 mt-1">{p.scripts_approved}/{p.chapters} approved · {p.chapters_rendered} rendered</div></td>
                    <td className="table-td"><StatusBadge status={p.status} /></td>
                    <td className="table-td text-xs">{fmtDate(p.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Storage (data drive)">
          <div className="space-y-3">
            <Progress value={usedFrac} color={st.level === 'critical' ? 'bg-red-500' : st.level === 'warning' ? 'bg-amber-500' : 'bg-brand-600'} />
            <div className="text-sm">{st.free_gb} GB free of {st.total_gb} GB</div>
            {st.level !== 'ok' && <Alert type={st.level === 'critical' ? 'error' : 'warning'}><AlertTriangle className="hidden" />Free space is low. Keep at least 5 GB free; clean temporary files in Settings or use cloud rendering.</Alert>}
            <Link to="/settings" className="btn-secondary w-full">Storage settings & system check</Link>
          </div>
          <div className="mt-6">
            <h3 className="font-medium mb-2">Workflow</h3>
            <ol className="text-sm space-y-1.5 list-decimal list-inside text-slate-600 dark:text-slate-400">
              <li>Upload documents (New Lecture)</li>
              <li>Review extraction & chapters</li>
              <li>Edit and approve scripts</li>
              <li>Generate narration (Voice Studio)</li>
              <li>Preview scenes, render MP4</li>
            </ol>
          </div>
        </Card>
      </div>
    </div>
  )
}
