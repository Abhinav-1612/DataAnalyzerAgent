import { ChevronRight, Menu, Moon, Sun } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { useWorkspace } from '../context/workspace'

const names = { analysis: 'New analysis', datasets: 'My datasets', history: 'Analysis history', reports: 'Reports', settings: 'Settings' }

export default function Topbar({ openMenu }) {
  const { pathname } = useLocation()
  const { health, settings, updateSettings } = useWorkspace()
  const section = names[pathname.split('/')[1]] || 'Dashboard'
  const dark = settings.theme === 'dark' || (settings.theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
  return <header className="topbar">
    <div className="breadcrumb">
      <button type="button" className="icon-button mobile-only" aria-label="Open navigation" onClick={openMenu}><Menu size={21} /></button>
      <Link to="/" className="desktop-crumb">Workspace</Link><ChevronRight size={14} className="desktop-crumb" /><strong>{section}</strong>
    </div>
    <div className="topbar-actions">
      <Link to="/settings" className={'api-status ' + (health.error ? 'offline' : health.loading ? 'checking' : '')}>
        <span />{health.error ? 'API offline' : health.loading ? 'Checking API' : 'API connected'}
      </Link>
      <button type="button" className="icon-button theme-toggle" aria-label={dark ? 'Use light theme' : 'Use dark theme'}
        onClick={() => updateSettings({ theme: dark ? 'light' : 'dark' })}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
    </div>
  </header>
}
