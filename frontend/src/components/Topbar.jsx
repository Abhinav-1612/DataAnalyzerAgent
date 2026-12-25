import { Bell, ChevronDown, Search } from 'lucide-react'

function Topbar() {
  return (
    <header className="flex h-[72px] items-center justify-between border-b border-slate-200 bg-white px-5 sm:px-8 lg:px-10">
      <div className="flex items-center gap-2 text-sm text-slate-400"><span className="hidden sm:inline">Workspace</span><span className="hidden sm:inline">/</span><span className="font-semibold text-slate-800">Overview</span></div>
      <div className="flex items-center gap-3"><button aria-label="Search" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100"><Search size={18} /></button><button aria-label="Notifications" className="relative rounded-lg p-2 text-slate-500 hover:bg-slate-100"><Bell size={18} /><span className="absolute right-2 top-2 size-1.5 rounded-full bg-indigo-500" /></button><button className="flex items-center gap-2 rounded-xl border border-slate-200 py-1.5 pl-1.5 pr-2 text-sm font-medium"><span className="flex size-8 items-center justify-center rounded-lg bg-amber-100 text-xs font-bold text-amber-800">IF</span><span className="hidden sm:inline">My workspace</span><ChevronDown size={15} className="text-slate-400" /></button></div>
    </header>
  )
}

export default Topbar
