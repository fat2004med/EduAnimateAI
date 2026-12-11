import React, { useEffect, useState } from 'react'
import { Clapperboard, RotateCcw } from 'lucide-react'
import { api, fmtDuration } from '../api'
import { Alert, Badge, Card, Empty, ErrorBox, NeedProject, PageHeader, Spinner, useApi, useProject, useToast } from '../components/ui'

export default function AnimationStudio() {
  const { projectId } = useProject()
  return <div className="space-y-6"><PageHeader title="Animation Studio" subtitle="Preview the animated scenes generated from your script and choose visual templates." icon={Clapperboard} /><NeedProject><Inner key={projectId} pid={projectId} /></NeedProject></div>
}

function Inner({ pid }) {
  const toast = useToast()
  const chs = useApi(`/api/projects/${pid}/chapters`)
  const tpl = useApi('/api/animation/templates')
  const proj = useApi(`/api/projects/${pid}`)
  const [cid, setCid] = useState(null)
  const [aspect, setAspect] = useState(null)
  const [theme, setTheme] = useState(null)
  const [idx, setIdx] = useState(0)
  const [replay, setReplay] = useState(0)
  useEffect(() => { if (!cid && chs.data) { const c = chs.data.find((x) => x.sections > 0); if (c) setCid(c.id) } }, [chs.data]) // eslint-disable-line
  useEffect(() => {
    if (proj.data && !aspect) { const v = proj.data.settings?.video || {}; setAspect(v.aspect || '16:9'); setTheme(v.theme || 'whiteboard') }
  }, [proj.data]) // eslint-disable-line
  const q = `aspect=${encodeURIComponent(aspect || '16:9')}&theme=${theme || 'whiteboard'}`
  const scenes = useApi(cid && aspect ? `/api/projects/${pid}/chapters/${cid}/scenes?${q}` : null, [cid, aspect, theme])
  const scene = scenes.data?.[idx]

  const setTemplate = async (template) => {
    try {
      await api.post(`/api/projects/${pid}/chapters/${cid}/scenes/visual`, { section_id: scene.section_id, template })
      toast('Template changed. If the script was approved it stays approved.', 'success')
      scenes.reload()
      setReplay((r) => r + 1)
    } catch (e) { toast(e.message, 'error') }
  }
  const saveDefaults = async () => {
    try { await api.patch(`/api/projects/${pid}`, { settings: { video: { ...(proj.data.settings?.video || {}), aspect, theme } } }); toast('Saved as project video settings', 'success') } catch (e) { toast(e.message, 'error') }
  }

  if (chs.loading && !chs.data) return <Spinner />
  if (chs.error) return <ErrorBox error={chs.error} onRetry={chs.reload} />
  const withScripts = (chs.data || []).filter((c) => c.sections > 0)
  if (!withScripts.length) return <Card><Empty title="No scripts yet">Generate chapter scripts in the Script Editor to see their scenes.</Empty></Card>
  const vertical = aspect === '9:16'
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap gap-3 items-end">
          <div><label className="label">Chapter</label><select className="input w-72" value={cid || ''} onChange={(e) => { setCid(e.target.value); setIdx(0) }}>{withScripts.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}</select></div>
          <div><label className="label">Format</label><select className="input" value={aspect || ''} onChange={(e) => setAspect(e.target.value)}><option value="16:9">16:9 landscape</option><option value="9:16">9:16 vertical</option></select></div>
          <div><label className="label">Visual theme</label><select className="input" value={theme || ''} onChange={(e) => setTheme(e.target.value)}>{(tpl.data?.themes || []).map((t) => <option key={t}>{t}</option>)}</select></div>
          <button className="btn-secondary" onClick={saveDefaults}>Use for this project</button>
        </div>
      </Card>
      {scenes.loading && !scenes.data ? <Spinner label="Building scenes…" /> : scenes.error ? <ErrorBox error={scenes.error} /> : scenes.data && (
        <div className="grid lg:grid-cols-3 gap-4">
          <Card title={`Scenes (${scenes.data.length})`} bodyClass="p-2 max-h-[75vh] overflow-auto">
            <ul className="space-y-1">
              {scenes.data.map((s, i) => (
                <li key={s.scene_id}>
                  <button onClick={() => { setIdx(i); setReplay((r) => r + 1) }} className={`w-full text-left rounded-lg p-2 flex gap-3 items-center ${i === idx ? 'bg-brand-50 dark:bg-brand-900/30' : 'hover:bg-slate-50 dark:hover:bg-slate-800'}`}>
                    <img loading="lazy" alt="" className={`${vertical ? 'w-12' : 'w-28'} rounded border border-slate-200 dark:border-slate-700`} src={`/api/projects/${pid}/chapters/${cid}/scenes/${i}/still.png?${q}`} />
                    <div className="text-xs"><div className="font-medium text-sm">{i + 1}. {s.visual_type.replace('_', ' ')}</div><div className="text-slate-500">{s.visual_category} · {fmtDuration(s.duration)}</div></div>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <div className="lg:col-span-2 space-y-4">
            {scene && (
              <>
                <Card title={`Scene ${idx + 1}: ${scene.visual_type.replace('_', ' ')}`} actions={<button className="btn-secondary py-1" onClick={() => setReplay((r) => r + 1)}><RotateCcw className="w-4 h-4" />Replay</button>}>
                  <div className={`mx-auto bg-slate-100 dark:bg-slate-800 rounded-lg overflow-hidden ${vertical ? 'max-w-xs' : ''}`}>
                    <object key={`${scene.scene_id}-${replay}-${q}`} type="image/svg+xml" data={`/api/projects/${pid}/chapters/${cid}/scenes/${idx}/svg?${q}&r=${replay}`} className="w-full block" aria-label="Animated scene preview" />
                  </div>
                  <p className="text-xs text-slate-500 mt-2">Browser preview (animated SVG). The MP4 is rendered from the same scene description on your CPU.</p>
                </Card>
                <Card title="Scene details">
                  <div className="grid md:grid-cols-2 gap-4 text-sm">
                    <div className="space-y-2">
                      <div><b>Scene ID:</b> {scene.scene_id}</div>
                      <div><b>Chapter ID:</b> {scene.chapter_id}</div>
                      <div><b>Duration:</b> {scene.duration}s {scene.is_title_card ? '(title card)' : ''}</div>
                      <div><b>Shapes:</b> {scene.shape_count}</div>
                      <div><b>Source:</b> {scene.source_reference?.length ? scene.source_reference.map((r) => `${r.document}${r.page ? ' p.' + r.page : r.slide ? ' slide ' + r.slide : ''}`).join('; ') : '—'}</div>
                      {!scene.is_title_card && (
                        <div><label className="label">Visual template</label>
                          <select className="input" value={scene.visual_type} onChange={(e) => setTemplate(e.target.value)}>
                            {(tpl.data?.templates || []).filter((t) => t.id !== 'title').map((t) => <option key={t.id} value={t.id}>{t.id.replace('_', ' ')} — {t.category}</option>)}
                          </select>
                        </div>
                      )}
                    </div>
                    <div>
                      <b>Narration</b>
                      <p className="text-slate-600 dark:text-slate-400 mt-1 max-h-48 overflow-auto">{scene.narration || '—'}</p>
                      <b className="block mt-2">On-screen text</b>
                      <div className="flex flex-wrap gap-1 mt-1">{scene.on_screen_text.map((t, i) => <Badge key={i}>{t}</Badge>)}</div>
                    </div>
                  </div>
                  {scene.visual_type === 'formula' && <div className="mt-3"><Alert type="info">Red symbol meanings mean the source did not explain that symbol — add the meaning in the Script Editor.</Alert></div>}
                </Card>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
