import { ChartNoAxesCombined, Database, FileText, History, LayoutGrid, Plus, Settings2, X } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import { useWorkspace } from '../context/workspace'

const links = [
  { to: '/', label: 'Dashboard', icon: LayoutGrid, end: true },
  { to: '/analysis', label: 'New analysis', icon: Plus },
  { to: '/datasets', label: 'My datasets', icon: Database },
  { to: '/history', label: 'Analysis history', icon: History },
  { to: '/reports', label: 'Reports', icon: FileText },
]

export default function Sidebar({ open, close }) {
  const { settings } = useWorkspace()
  const initials = settings.name.trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join('').toUpperCase() || 'A'
  return <aside className={'sidebar ' + (open ? 'sidebar-open' : '')} aria-label="Workspace navigation">
    <div className="brand-row">
      <Link to="/" className="brand" onClick={close}>
        <span className="brand-mark"><ChartNoAxesCombined size={21} strokeWidth={2.35} /></span>
        <span>InsightForge<span className="brand-ai"> AI</span></span>
      </Link>
      <button type="button" aria-label="Close navigation" onClick={close} className="icon-button mobile-only"><X size={19} /></button>
    </div>
    <nav className="nav-list">
      <span className="nav-heading">Workspace</span>
      {links.map(({ to, label, icon: Icon, end }) => <NavLink key={to} to={to} end={end} onClick={close}
        className={({ isActive }) => isActive ? 'nav-item selected' : 'nav-item'}>
        <Icon size={18} strokeWidth={1.85} /><span>{label}</span>
      </NavLink>)}
    </nav>
    <div className="sidebar-footer">
      <NavLink to="/settings" onClick={close} className={({ isActive }) => isActive ? 'nav-item selected' : 'nav-item'}>
        <Settings2 size={18} /><span>Settings</span>
      </NavLink>
      <Link to="/settings" onClick={close} className="profile-link" aria-label="User profile settings">
        <span className="avatar">{initials}</span><span className="profile-text"><strong>{settings.name}</strong><small>Personal workspace</small></span>
      </Link>
    </div>
  </aside>
}
