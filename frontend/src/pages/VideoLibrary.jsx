import React, { useState } from 'react'
import { BookOpen, Download, FolderOutput, Play } from 'lucide-react'
import { api, fileUrl, fmtDuration, vttUrl } from '../api'
import { Badge, Card, Empty, ErrorBox, Modal, PageHeader, Spinner, useApi, useToast } from '../components/ui'

export default function VideoLibrary() {
  const { data, error, loading, reload } = useApi('/api/videos')
  const [play, setPlay] = useState(null)
  const toast = useToast()
  const copy = async (path) => {
    try { const r = await api.post('/api/files/copy-to-output', { path }); toast(`Copied to ${r.copied_to}`, 'success') } catch (e) { toast(e.message, 'error') }
  }
  return (
    <div className="space-y-6">
      <PageHeader title="Video Library" subtitle="Rendered lectures and chapter videos. Only files that really exist on disk are listed." icon={BookOpen} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Spinner /> : !data?.length ? <Card><Empty icon={BookOpen} title="No videos yet">Render a project in the Rendering Center (or import cloud results) to see videos here.</Empty></Card> : data.map((p) => (
        <Card key={p.project_id} title={p.project_name}>
          {p.final && (
            <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-lg bg-brand-50 dark:bg-brand-900/20 mb-4">
              <div><div className="font-semibold">Complete lecture</div><div className="text-sm text-slate-600 dark:text-slate-400">{fmtDuration(p.final.duration)} · {p.final.size_mb} MB · MP4 with embedded subtitles + SRT</div></div>
              <div className="flex gap-2">
                <button className="btn-primary" onClick={() => setPlay({ title: `${p.project_name} — full lecture`, ...p.final })}><Play className="w-4 h-4" />Play</button>
                <a className="btn-secondary" href={fileUrl(p.final.video, true)}><Download className="w-4 h-4" />MP4</a>
                <a className="btn-secondary" href={fileUrl(p.final.subtitles, true)}><Download className="w-4 h-4" />SRT</a>
                <button className="btn-secondary" title="Copy to the output folder set in Settings" onClick={() => copy(p.final.video)}><FolderOutput className="w-4 h-4" /></button>
              </div>
            </div>
          )}
          <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
            {p.chapters.map((c) => (
              <div key={c.chapter_id} className="border border-slate-200 dark:border-slate-800 rounded-lg p-3">
                <div className="font-medium text-sm">{c.title} {c.origin === 'cloud' && <Badge color="purple">cloud</Badge>}</div>
                <div className="text-xs text-slate-500">{fmtDuration(c.duration)} · {c.size_mb} MB</div>
                <div className="flex gap-1 mt-2">
                  <button className="btn-secondary py-1" onClick={() => setPlay({ title: c.title, ...c })}><Play className="w-4 h-4" />Play</button>
                  <a className="btn-ghost py-1" href={fileUrl(c.video, true)}><Download className="w-4 h-4" />MP4</a>
                  {c.subtitles && <a className="btn-ghost py-1" href={fileUrl(c.subtitles, true)}>SRT</a>}
                </div>
              </div>
            ))}
          </div>
        </Card>
      ))}
      <Modal open={!!play} onClose={() => setPlay(null)} title={play?.title} wide>
        {play && (
          <video controls autoPlay className="w-full rounded-lg bg-black" src={fileUrl(play.video)}>
            {play.subtitles && <track kind="subtitles" srcLang="en" label="Subtitles" src={vttUrl(play.subtitles)} default />}
          </video>
        )}
      </Modal>
    </div>
  )
}
