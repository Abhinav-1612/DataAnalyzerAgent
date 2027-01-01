import { ChartNoAxesCombined, ChevronRight, Database, FileText, History, House, Plus, Settings2, X } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import { useWorkspace } from '../context/workspace'

const links = [
  { to: '/', label: 'Dashboard', icon: House, end: true },
  { to: '/analysis', label: 'New analysis', icon: Plus },
  { to: '/datasets', label: 'My datasets', icon: Database },
  { to: '/history', label: 'Analysis history', icon: History },
  { to: '/reports', label: 'Reports', icon: FileText },
  { to: '/settings', label: 'Settings', icon: Settings2 },
]

export default function Sidebar({ open, close }) {
  const { settings } = useWorkspace()
  const initials = settings.name.trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join('').toUpperCase() || 'A'
  return <aside className={'sidebar ' + (open ? 'sidebar-open' : '')} aria-label="Workspace navigation">
    <div className="brand-row">
      <Link to="/welcome" className="brand" title="View landing page" onClick={close}>
        <span className="brand-mark"><ChartNoAxesCombined size={21} strokeWidth={2.35} /></span>
        <span className="brand-wordmark">InsightForge<span className="brand-ai"> AI</span></span>
      </Link>
      <p className="brand-caption">Your AI data analyst</p>
      <button type="button" aria-label="Close navigation" onClick={close} className="icon-button mobile-only"><X size={19} /></button>
    </div>
    <nav className="nav-list" aria-label="Workspace">
      {links.map(({ to, label, icon: Icon, end }) => <NavLink key={to} to={to} end={end} onClick={close}
        className={({ isActive }) => isActive ? 'nav-item selected' : 'nav-item'}>
        <Icon size={18} strokeWidth={1.85} /><span>{label}</span>
      </NavLink>)}
    </nav>
    <div className="sidebar-footer">
      <Link to="/settings" onClick={close} className="profile-link" aria-label="User profile settings">
        <span className="avatar">{initials}</span><span className="profile-text"><strong>{settings.name}</strong><small>Personal workspace</small></span>
        <ChevronRight className="profile-arrow" size={16} aria-hidden="true" />
      </Link>
    </div>
  </aside>
}
