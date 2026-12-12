import React, { useEffect, useState } from 'react'
import { NavLink, Route, Routes, useLocation } from 'react-router-dom'
import {
  BookOpen, Clapperboard, FileSearch, FileText, Film, FolderOpen, GraduationCap, HelpCircle, History,
  LayoutDashboard, Mic, Moon, PenSquare, PlusCircle, Settings as SettingsIcon, Sun, Video, Wifi, WifiOff,
} from 'lucide-react'
import { api } from './api'
import { ProjectPicker } from './components/ui'
import Dashboard from './pages/Dashboard'
import NewLecture from './pages/NewLecture'
import DocumentLibrary from './pages/DocumentLibrary'
import DocumentAnalysis from './pages/DocumentAnalysis'
import ScriptEditor from './pages/ScriptEditor'
import VoiceStudio from './pages/VoiceStudio'
import AnimationStudio from './pages/AnimationStudio'
import RenderingCenter from './pages/RenderingCenter'
import VideoLibrary from './pages/VideoLibrary'
import TutorialStudio from './pages/TutorialStudio'
import ProjectHistory from './pages/ProjectHistory'
import Settings from './pages/Settings'
import Help from './pages/Help'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/new', label: 'New Lecture', icon: PlusCircle },
  { to: '/documents', label: 'Document Library', icon: FolderOpen },
  { to: '/analysis', label: 'Document Analysis', icon: FileSearch, project: true },
  { to: '/script', label: 'Lecture Script Editor', icon: PenSquare, project: true },
  { to: '/voice', label: 'Voice Studio', icon: Mic, project: true },
  { to: '/animation', label: 'Animation Studio', icon: Clapperboard, project: true },
  { to: '/render', label: 'Rendering Center', icon: Film, project: true },
  { to: '/videos', label: 'Video Library', icon: BookOpen },
  { to: '/tutorial', label: 'Tutorial Voiceover', icon: Video },
  { to: '/history', label: 'Project History', icon: History },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
  { to: '/help', label: 'Help & Tutorials', icon: HelpCircle },
]

export default function App() {
  const [dark, setDark] = useState(() => localStorage.getItem('edu.theme') === 'dark')
  const [online, setOnline] = useState(null)
  const loc = useLocation()
  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    localStorage.setItem('edu.theme', dark ? 'dark' : 'light')
  }, [dark])
  useEffect(() => {
    const check = () => api.get('/api/health').then(() => setOnline(true)).catch(() => setOnline(false))
    check()
    const t = setInterval(check, 10000)
    return () => clearInterval(t)
  }, [])
  const showPicker = NAV.find((n) => n.to === loc.pathname)?.project
  return (
    <div className="min-h-screen flex">
      <aside className="w-64 shrink-0 bg-white dark:bg-slate-900 border-r border-slate-200 dark:border-slate-800 flex flex-col sticky top-0 h-screen">
        <div className="px-5 py-5 flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-brand-600 flex items-center justify-center"><GraduationCap className="w-5 h-5 text-white" /></div>
          <div>
            <div className="font-bold text-slate-900 dark:text-white leading-tight">EduAnimate AI</div>
            <div className="text-xs text-slate-500">Lecture & animation generator</div>
          </div>
        </div>
        <nav className="flex-1 overflow-y-auto px-3 space-y-0.5">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2 rounded-lg text-sm ${isActive ? 'bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300 font-medium' : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
              <Icon className="w-4 h-4" />{label}
            </NavLink>
          ))}
        </nav>
        <div className="p-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <span className={`text-xs flex items-center gap-1.5 ${online ? 'text-emerald-600' : online === false ? 'text-red-600' : 'text-slate-400'}`}>
            {online === false ? <WifiOff className="w-3.5 h-3.5" /> : <Wifi className="w-3.5 h-3.5" />}
            {online ? 'Local backend online' : online === false ? 'Backend offline' : 'Connecting…'}
          </span>
          <button className="btn-ghost p-2" title="Toggle light/dark theme" onClick={() => setDark(!dark)}>{dark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}</button>
        </div>
      </aside>
      <main className="flex-1 min-w-0">
        {showPicker && (
          <div className="sticky top-0 z-20 bg-slate-50/90 dark:bg-slate-950/90 backdrop-blur border-b border-slate-200 dark:border-slate-800 px-8 py-3 flex items-center gap-3">
            <FileText className="w-4 h-4 text-slate-500" /><span className="muted">Project:</span><ProjectPicker />
          </div>
        )}
        <div className="px-8 py-6 max-w-7xl">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/new" element={<NewLecture />} />
            <Route path="/documents" element={<DocumentLibrary />} />
            <Route path="/analysis" element={<DocumentAnalysis />} />
            <Route path="/script" element={<ScriptEditor />} />
            <Route path="/voice" element={<VoiceStudio />} />
            <Route path="/animation" element={<AnimationStudio />} />
            <Route path="/render" element={<RenderingCenter />} />
            <Route path="/videos" element={<VideoLibrary />} />
            <Route path="/tutorial" element={<TutorialStudio />} />
            <Route path="/history" element={<ProjectHistory />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/help" element={<Help />} />
            <Route path="*" element={<Dashboard />} />
          </Routes>
        </div>
      </main>
    </div>
  )
}
