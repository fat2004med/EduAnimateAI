import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from 'lucide-react'
import { api } from '../api'

// ---------------------------------------------------------------- toasts
const ToastCtx = createContext(() => {})
export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const push = useCallback((message, type = 'info') => {
    const id = Math.random().toString(36).slice(2)
    setItems((x) => [...x, { id, message, type }])
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), type === 'error' ? 9000 : 4500)
  }, [])
  const icons = { success: CheckCircle2, error: XCircle, warning: AlertTriangle, info: Info }
  const colors = { success: 'border-emerald-500', error: 'border-red-500', warning: 'border-amber-500', info: 'border-brand-500' }
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 space-y-2 w-96 max-w-[90vw]">
        {items.map((t) => {
          const I = icons[t.type] || Info
          return (
            <div key={t.id} className={`card border-l-4 ${colors[t.type]} p-3 flex gap-2 items-start`}>
              <I className="w-5 h-5 shrink-0 mt-0.5" />
              <div className="text-sm flex-1 whitespace-pre-line">{t.message}</div>
              <button className="text-slate-400" onClick={() => setItems((x) => x.filter((y) => y.id !== t.id))}><X className="w-4 h-4" /></button>
            </div>
          )
        })}
      </div>
    </ToastCtx.Provider>
  )
}
export const useToast = () => useContext(ToastCtx)

// ---------------------------------------------------------------- project context
const ProjectCtx = createContext({ projectId: null, setProjectId: () => {} })
export function ProjectProvider({ children }) {
  const [projectId, setPid] = useState(() => localStorage.getItem('edu.project') || null)
  const setProjectId = (id) => {
    setPid(id)
    if (id) localStorage.setItem('edu.project', id)
    else localStorage.removeItem('edu.project')
  }
  return <ProjectCtx.Provider value={{ projectId, setProjectId }}>{children}</ProjectCtx.Provider>
}
export const useProject = () => useContext(ProjectCtx)

// ---------------------------------------------------------------- data hook
export function useApi(url, deps = [], { interval } = {}) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(!!url)
  const alive = useRef(true)
  const load = useCallback(async (quiet = false) => {
    if (!url) { setData(null); setLoading(false); return }
    if (!quiet) setLoading(true)
    try {
      const d = await api.get(url)
      if (alive.current) { setData(d); setError(null) }
    } catch (e) {
      if (alive.current) setError(e)
    } finally {
      if (alive.current) setLoading(false)
    }
  }, [url])
  useEffect(() => {
    alive.current = true
    load()
    let t
    if (interval) t = setInterval(() => load(true), interval)
    return () => { alive.current = false; if (t) clearInterval(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, ...deps])
  return { data, error, loading, reload: load, setData }
}

// ---------------------------------------------------------------- primitives
export function PageHeader({ title, subtitle, actions, icon: Icon }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 mb-6">
      <div className="flex items-center gap-3">
        {Icon && <div className="w-10 h-10 rounded-xl bg-brand-100 dark:bg-brand-900/40 text-brand-700 dark:text-brand-300 flex items-center justify-center"><Icon className="w-5 h-5" /></div>}
        <div>
          <h1 className="h1">{title}</h1>
          {subtitle && <p className="muted mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function Card({ title, actions, children, className = '', bodyClass = 'p-5' }) {
  return (
    <div className={`card ${className}`}>
      {(title || actions) && (
        <div className="flex items-center justify-between gap-3 px-5 py-3 border-b border-slate-100 dark:border-slate-800">
          <h2 className="font-semibold text-slate-900 dark:text-white">{title}</h2>
          {actions && <div className="flex gap-2">{actions}</div>}
        </div>
      )}
      <div className={bodyClass}>{children}</div>
    </div>
  )
}

const BADGE = {
  green: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300',
  blue: 'bg-brand-100 text-brand-800 dark:bg-brand-900/40 dark:text-brand-300',
  amber: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300',
  red: 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300',
  gray: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  purple: 'bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-300',
}
export function Badge({ color = 'gray', children, title }) {
  return <span title={title} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${BADGE[color]}`}>{children}</span>
}

const STATUS_COLORS = {
  completed: 'green', approved: 'green', extracted: 'green', ok: 'green', imported: 'green',
  processing: 'blue', pending: 'gray', draft: 'amber', none: 'gray', partial: 'amber', silent: 'amber',
  failed: 'red', interrupted: 'purple', cancelled: 'gray', dismissed: 'gray', warning: 'amber', critical: 'red',
}
export function StatusBadge({ status }) {
  const labels = { none: 'no script', silent: 'silent track' }
  return <Badge color={STATUS_COLORS[status] || 'gray'}>{status === 'processing' && <Loader2 className="w-3 h-3 animate-spin" />}{labels[status] || status}</Badge>
}

export function Progress({ value = 0, color = 'bg-brand-600' }) {
  return (
    <div className="w-full h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
      <div className={`h-full ${color} transition-all`} style={{ width: `${Math.max(0, Math.min(100, value * 100))}%` }} />
    </div>
  )
}

export function Empty({ icon: Icon = Info, title, children, action }) {
  return (
    <div className="text-center py-12 px-6">
      <div className="mx-auto w-12 h-12 rounded-full bg-slate-100 dark:bg-slate-800 flex items-center justify-center mb-3"><Icon className="w-6 h-6 text-slate-500" /></div>
      <h3 className="font-semibold text-slate-900 dark:text-white">{title}</h3>
      {children && <p className="muted mt-1 max-w-md mx-auto">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function Alert({ type = 'info', children, title }) {
  const s = {
    info: 'bg-brand-50 border-brand-200 text-brand-900 dark:bg-brand-900/20 dark:border-brand-800 dark:text-brand-200',
    warning: 'bg-amber-50 border-amber-200 text-amber-900 dark:bg-amber-900/20 dark:border-amber-800 dark:text-amber-200',
    error: 'bg-red-50 border-red-200 text-red-900 dark:bg-red-900/20 dark:border-red-800 dark:text-red-200',
    success: 'bg-emerald-50 border-emerald-200 text-emerald-900 dark:bg-emerald-900/20 dark:border-emerald-800 dark:text-emerald-200',
  }[type]
  const I = { info: Info, warning: AlertTriangle, error: XCircle, success: CheckCircle2 }[type]
  return (
    <div className={`border rounded-lg p-3 text-sm flex gap-2 ${s}`}>
      <I className="w-5 h-5 shrink-0" />
      <div>{title && <div className="font-semibold mb-0.5">{title}</div>}{children}</div>
    </div>
  )
}

export function Modal({ open, onClose, title, children, footer, wide }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-40 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className={`card w-full ${wide ? 'max-w-4xl' : 'max-w-lg'} max-h-[90vh] flex flex-col`} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-100 dark:border-slate-800">
          <h3 className="font-semibold">{title}</h3>
          <button className="btn-ghost p-1" onClick={onClose}><X className="w-5 h-5" /></button>
        </div>
        <div className="p-5 overflow-auto">{children}</div>
        {footer && <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  )
}

export function Spinner({ label }) {
  return <div className="flex items-center gap-2 muted py-6 justify-center"><Loader2 className="w-5 h-5 animate-spin" />{label || 'Loading…'}</div>
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <Alert type="error" title="Something went wrong">
      {error.message}
      {onRetry && <button className="ml-2 underline" onClick={() => onRetry()}>Retry</button>}
    </Alert>
  )
}

export function Stat({ label, value, icon: Icon, hint }) {
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between">
        <span className="muted">{label}</span>
        {Icon && <Icon className="w-5 h-5 text-brand-600" />}
      </div>
      <div className="text-2xl font-semibold mt-1 text-slate-900 dark:text-white">{value}</div>
      {hint && <div className="text-xs text-slate-500 mt-1">{hint}</div>}
    </div>
  )
}

export function ProjectPicker({ required = true }) {
  const { projectId, setProjectId } = useProject()
  const { data } = useApi('/api/projects')
  useEffect(() => {
    if (data && projectId && !data.find((p) => p.id === projectId)) setProjectId(null)
    if (data && !projectId && data.length && required) setProjectId(data[0].id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])
  return (
    <select className="input w-64" value={projectId || ''} onChange={(e) => setProjectId(e.target.value || null)}>
      <option value="">{data && data.length ? 'Select a project…' : 'No projects yet'}</option>
      {(data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select>
  )
}

export function NeedProject({ children }) {
  const { projectId } = useProject()
  if (!projectId) return <Card><Empty title="No project selected">Choose a project in the selector above, or create one on the New Lecture page.</Empty></Card>
  return children
}

export function useJob(jobId, onDone) {
  const [job, setJob] = useState(null)
  useEffect(() => {
    if (!jobId) return
    let stop = false
    const tick = async () => {
      try {
        const j = await api.get(`/api/jobs/${jobId}`)
        if (stop) return
        setJob(j)
        if (['completed', 'failed', 'cancelled', 'interrupted'].includes(j.status)) { onDone && onDone(j); return }
      } catch { /* keep polling */ }
      if (!stop) setTimeout(tick, 1200)
    }
    tick()
    return () => { stop = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId])
  return job
}

export function JobCard({ job, onCancel, onResume, compact }) {
  if (!job) return null
  const color = job.status === 'failed' ? 'bg-red-500' : job.status === 'completed' ? 'bg-emerald-500' : 'bg-brand-600'
  return (
    <div className="border border-slate-200 dark:border-slate-800 rounded-lg p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium">{job.kind.replace('_', ' ')} <StatusBadge status={job.status} /></div>
        <div className="flex gap-2">
          {['processing', 'pending'].includes(job.status) && onCancel && <button className="btn-secondary py-1" onClick={() => onCancel(job.id)}>Cancel</button>}
          {['failed', 'interrupted', 'cancelled'].includes(job.status) && onResume && <button className="btn-secondary py-1" onClick={() => onResume(job.id)}>Resume</button>}
        </div>
      </div>
      <Progress value={job.progress} color={color} />
      <div className="text-xs text-slate-500 flex justify-between"><span>{job.message}</span><span>{Math.round((job.progress || 0) * 100)}%</span></div>
      {!compact && job.log && <details><summary className="text-xs cursor-pointer text-slate-500">Log</summary><pre className="text-xs bg-slate-50 dark:bg-slate-950 p-2 rounded max-h-48 overflow-auto whitespace-pre-wrap">{job.log}</pre></details>}
      {!compact && job.status === 'failed' && job.error && <details><summary className="text-xs cursor-pointer text-red-600">Error details</summary><pre className="text-xs bg-red-50 dark:bg-red-950/30 p-2 rounded max-h-48 overflow-auto whitespace-pre-wrap">{job.error}</pre></details>}
    </div>
  )
}
