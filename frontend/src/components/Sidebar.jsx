import { BarChart3, CircleHelp, Database, FileClock, LayoutDashboard, Settings2, Sparkles } from 'lucide-react'
import { NavLink } from 'react-router-dom'

const links = [
  { label: 'Overview', to: '/', icon: LayoutDashboard },
  { label: 'Datasets', to: '/datasets', icon: Database },
  { label: 'Analyses', to: '/analyses', icon: BarChart3 },
  { label: 'History', to: '/history', icon: FileClock },
]

function Sidebar() {
  return (
    <aside className="flex w-full flex-col border-b border-slate-200 bg-white px-5 py-4 lg:min-h-screen lg:w-64 lg:border-r lg:border-b-0 lg:px-4 lg:py-6">
      <a className="mb-5 flex items-center gap-3 px-2 lg:mb-10" href="/" aria-label="InsightForge home">
        <span className="flex size-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-lg shadow-indigo-200"><Sparkles size={20} /></span>
        <span><span className="block text-sm font-bold tracking-tight">InsightForge</span><span className="block text-[11px] font-medium text-slate-400">AI ANALYTICS</span></span>
      </a>
      <p className="mb-2 hidden px-3 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400 lg:block">Workspace</p>
      <nav className="flex gap-1 overflow-x-auto lg:flex-col">
        {links.map(({ label, to, icon: Icon }) => (
          <NavLink key={label} to={to} end={to === '/'} className={({ isActive }) => `flex shrink-0 items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900'}`}>
            <Icon size={17} strokeWidth={1.8} />{label}
          </NavLink>
        ))}
      </nav>
      <div className="mt-auto hidden space-y-1 pt-8 lg:block">
        <a href="#help" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm text-slate-500 hover:bg-slate-50"><CircleHelp size={17} />Help center</a>
        <a href="#settings" className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm text-slate-500 hover:bg-slate-50"><Settings2 size={17} />Settings</a>
        <div className="mt-5 rounded-2xl bg-slate-50 p-4"><div className="mb-2 flex items-center justify-between text-xs font-semibold"><span>Workspace storage</span><span>0%</span></div><div className="h-1.5 overflow-hidden rounded-full bg-slate-200"><div className="h-full w-0 rounded-full bg-indigo-500" /></div><p className="mt-2 text-[11px] text-slate-500">Upload a dataset to get started.</p></div>
      </div>
    </aside>
  )
}

export default Sidebar
