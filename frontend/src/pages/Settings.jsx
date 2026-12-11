import React, { useEffect, useState } from 'react'
import { CheckCircle2, Cpu, HardDrive, RefreshCw, Save, Settings as SettingsIcon, Trash2, XCircle } from 'lucide-react'
import { api, LANG_LABELS } from '../api'
import { Alert, Card, ErrorBox, PageHeader, Progress, Spinner, useApi, useToast } from '../components/ui'

export default function Settings() {
  const [tab, setTab] = useState('general')
  const tabs = [['general', 'General'], ['video', 'Video defaults'], ['storage', 'Storage'], ['paths', 'Tools & paths'], ['system', 'System check']]
  return (
    <div className="space-y-6">
      <PageHeader title="Settings" subtitle="Preferences are stored in settings.json in your data folder." icon={SettingsIcon} />
      <div className="flex gap-1 flex-wrap">{tabs.map(([k, l]) => <button key={k} className={tab === k ? 'btn-primary' : 'btn-secondary'} onClick={() => setTab(k)}>{l}</button>)}</div>
      {tab === 'system' ? <SystemCheck /> : tab === 'storage' ? <><SettingsForm section="storage" /><StorageCard /></> : <SettingsForm section={tab} />}
    </div>
  )
}

function SettingsForm({ section }) {
  const toast = useToast()
  const { data, error, reload } = useApi('/api/settings')
  const [s, setS] = useState(null)
  useEffect(() => { if (data) setS(data.settings) }, [data])
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!s) return <Spinner />
  const set = (k, v) => setS({ ...s, [k]: v })
  const setV = (k, v) => setS({ ...s, video: { ...s.video, [k]: v } })
  const save = async () => {
    try { const r = await api.put('/api/settings', { settings: s }); setS(r.settings); toast('Settings saved', 'success') } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Card actions={<button className="btn-primary" onClick={save}><Save className="w-4 h-4" />Save</button>} title={{ general: 'General', video: 'Video defaults', storage: 'Storage', paths: 'Tools & paths' }[section]}>
      <div className="grid md:grid-cols-2 gap-4">
        {section === 'general' && <>
          <div><label className="label">Default lecture language</label><select className="input" value={s.default_language} onChange={(e) => set('default_language', e.target.value)}>{Object.entries(LANG_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
          <div><label className="label">Speaking rate for duration estimates (words/min)</label><input type="number" className="input" min={80} max={220} value={s.speaking_wpm} onChange={(e) => set('speaking_wpm', parseInt(e.target.value || '140'))} /></div>
          <div><label className="label">Maximum upload size (MB)</label><input type="number" className="input" min={1} max={500} value={s.max_upload_mb} onChange={(e) => set('max_upload_mb', parseInt(e.target.value || '50'))} /></div>
          <div><label className="label">Processing mode shown on dashboard</label><select className="input" value={s.processing_mode} onChange={(e) => set('processing_mode', e.target.value)}><option value="local">Local</option><option value="cloud">Cloud (Colab/Kaggle)</option></select></div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={s.ocr_enabled} onChange={(e) => set('ocr_enabled', e.target.checked)} />Always try OCR on scanned PDF pages</label>
          <div><label className="label">OCR language (Tesseract code)</label><input className="input" value={s.ocr_language} onChange={(e) => set('ocr_language', e.target.value)} placeholder="eng, urd, hin, eng+urd" /></div>
          <div><label className="label">Pause between lecture sections (seconds)</label><input type="number" step="0.1" min="0" max="3" className="input" value={s.section_pause} onChange={(e) => set('section_pause', parseFloat(e.target.value || '0.7'))} /></div>
        </>}
        {section === 'video' && <>
          <div><label className="label">Resolution</label><select className="input" value={s.video.resolution} onChange={(e) => setV('resolution', e.target.value)}><option value="720p">1280×720 (720p)</option><option value="1080p">1920×1080 (1080p)</option></select></div>
          <div><label className="label">Aspect</label><select className="input" value={s.video.aspect} onChange={(e) => setV('aspect', e.target.value)}><option value="16:9">16:9</option><option value="9:16">9:16 vertical</option></select></div>
          <div><label className="label">FPS</label><select className="input" value={s.video.fps} onChange={(e) => setV('fps', parseInt(e.target.value))}><option value={24}>24</option><option value={25}>25</option><option value={30}>30</option></select></div>
          <div><label className="label">Supersampling</label><select className="input" value={s.video.supersample} onChange={(e) => setV('supersample', parseInt(e.target.value))}><option value={1}>Off</option><option value={2}>2×</option></select></div>
          <div><label className="label">Visual theme</label><select className="input" value={s.video.theme} onChange={(e) => setV('theme', e.target.value)}><option>whiteboard</option><option>chalkboard</option><option>modern</option></select></div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={s.video.title_card} onChange={(e) => setV('title_card', e.target.checked)} />Chapter title cards</label>
        </>}
        {section === 'storage' && <>
          <div><label className="label">Minimum free space to keep (GB)</label><input type="number" className="input" min={1} value={s.storage_min_free_gb} onChange={(e) => set('storage_min_free_gb', parseFloat(e.target.value || '5'))} /></div>
          <div><label className="label">Show a warning below (GB)</label><input type="number" className="input" min={1} value={s.storage_warning_gb} onChange={(e) => set('storage_warning_gb', parseFloat(e.target.value || '8'))} /></div>
          <div className="md:col-span-2"><label className="label">Output folder for cloud job ZIPs and copied videos (empty = data folder\Exports)</label><input className="input" value={s.export_dir} onChange={(e) => set('export_dir', e.target.value)} placeholder="D:\EduAnimateAI\Exports" /></div>
          <p className="text-xs text-slate-500 md:col-span-2">The data folder itself is chosen during setup (default <code>D:\EduAnimateAI</code>). To move it, set the EDUANIMATE_DATA_DIR environment variable or edit <code>backend\data_location.txt</code> and restart.</p>
        </>}
        {section === 'paths' && <>
          <div className="md:col-span-2"><label className="label">FFmpeg folder (leave empty to use PATH or tools\ffmpeg\bin)</label><input className="input" value={s.ffmpeg_dir} onChange={(e) => set('ffmpeg_dir', e.target.value)} placeholder="C:\ffmpeg\bin" /></div>
          <div className="md:col-span-2"><label className="label">Piper executable (optional; the piper-tts Python package is used by default)</label><input className="input" value={s.piper_exe} onChange={(e) => set('piper_exe', e.target.value)} placeholder="C:\piper\piper.exe" /></div>
          <div className="md:col-span-2"><label className="label">Custom fonts folder (optional .ttf files, e.g. for Urdu Nastaliq)</label><input className="input" value={s.custom_font_dir} onChange={(e) => set('custom_font_dir', e.target.value)} /></div>
        </>}
      </div>
    </Card>
  )
}

function StorageCard() {
  const toast = useToast()
  const { data, reload } = useApi('/api/system/storage')
  if (!data) return <Spinner />
  const clean = async () => {
    try { const r = await api.post('/api/system/cleanup-temp'); toast(`Removed ${r.files_removed} temporary file(s), freed ${r.freed_mb} MB`, 'success'); reload() } catch (e) { toast(e.message, 'error') }
  }
  const used = data.disk.total_gb ? data.disk.used_gb / data.disk.total_gb : 0
  return (
    <Card title="Storage usage" actions={<button className="btn-secondary" onClick={clean}><Trash2 className="w-4 h-4" />Clean temporary files</button>}>
      <div className="space-y-3 text-sm">
        <div>Data folder: <code>{data.data_dir}</code></div>
        <Progress value={used} color={data.level === 'critical' ? 'bg-red-500' : data.level === 'warning' ? 'bg-amber-500' : 'bg-brand-600'} />
        <div>{data.disk.free_gb} GB free of {data.disk.total_gb} GB {data.system_drive && <span className="text-slate-500"> · System drive C: {data.system_drive.free_gb} GB free</span>}</div>
        {data.level !== 'ok' && <Alert type={data.level === 'critical' ? 'error' : 'warning'}>Free space is below your threshold. Rendering will warn before starting.</Alert>}
        <div className="grid sm:grid-cols-3 md:grid-cols-4 gap-2">{Object.entries(data.usage_mb).map(([k, v]) => <div key={k} className="border border-slate-200 dark:border-slate-800 rounded p-2"><div className="text-xs text-slate-500">{k}</div><div className="font-medium">{v} MB</div></div>)}</div>
        <p className="text-xs text-slate-500">Cleaning removes only temporary and partial files. Original documents and completed videos are never deleted automatically.</p>
      </div>
    </Card>
  )
}

function Row({ ok, label, children }) {
  return <div className="flex items-start gap-2 py-2 border-b border-slate-100 dark:border-slate-800 text-sm">{ok === undefined ? <Cpu className="w-4 h-4 mt-0.5 text-slate-400" /> : ok ? <CheckCircle2 className="w-4 h-4 mt-0.5 text-emerald-600" /> : <XCircle className="w-4 h-4 mt-0.5 text-red-600" />}<div className="w-36 shrink-0 font-medium">{label}</div><div className="flex-1 break-all">{children}</div></div>
}

function SystemCheck() {
  const { data, error, loading, reload } = useApi('/api/system/check')
  if (loading && !data) return <Spinner label="Checking your system…" />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  return (
    <Card title="Hardware & software compatibility" actions={<button className="btn-secondary" onClick={() => reload()}><RefreshCw className="w-4 h-4" />Re-check</button>}>
      <Row label="Operating system">{data.os}</Row>
      <Row ok={data.python.ok} label="Python">{data.python.version} — {data.python.executable}</Row>
      <Row label="CPU">{data.cpu.name} · {data.cpu.physical} cores / {data.cpu.logical} threads</Row>
      <Row ok={(data.ram.total_gb || 0) >= 7} label="RAM">{data.ram.total_gb} GB total, {data.ram.available_gb} GB available</Row>
      <Row label="GPU">{data.gpu.names.join(', ')} — {data.gpu.note}</Row>
      {data.disks.map((d) => <Row key={d.path} ok={(d.free_gb || 0) >= 5} label={<><HardDrive className="w-4 h-4 inline" /> Disk</>}>{d.path}: {d.free_gb} GB free of {d.total_gb} GB</Row>)}
      <Row ok={data.ffmpeg.available} label="FFmpeg">{data.ffmpeg.detail}{data.ffmpeg.available && !data.ffmpeg.libx264 && ' — WARNING: libx264 encoder missing'}</Row>
      <Row ok={data.tts.available} label="Piper TTS">{data.tts.detail}</Row>
      {data.voice_engines && data.voice_engines.map((e) => <Row key={e.id} ok={e.available} label={e.name}>{e.detail}</Row>)}
      <Row ok={data.ocr.available} label="Tesseract OCR (optional)">{data.ocr.available ? data.ocr.path : 'Not installed — scanned PDFs cannot be read (optional)'}</Row>
      <Row ok={!!data.fonts.latin} label="Fonts">{data.fonts.latin || 'none found'}{data.fonts.devanagari ? ` · Hindi: ${data.fonts.devanagari}` : ''}{!data.fonts.complex_script_shaping && ' · Urdu/Hindi text shaping (libraqm) not available: complex scripts may render imperfectly in videos'}</Row>
      {data.recommendations.length > 0 && <div className="mt-4 space-y-2">{data.recommendations.map((r, i) => <Alert key={i} type="warning">{r}</Alert>)}</div>}
      {data.recommendations.length === 0 && <div className="mt-4"><Alert type="success">Your system is ready for local processing.</Alert></div>}
    </Card>
  )
}
