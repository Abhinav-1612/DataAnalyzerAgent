function StatCard({ label, value, detail, icon: Icon, tint = 'indigo' }) {
  const colors = { indigo: 'bg-indigo-50 text-indigo-600', emerald: 'bg-emerald-50 text-emerald-600', amber: 'bg-amber-50 text-amber-600', violet: 'bg-violet-50 text-violet-600' }
  return <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm shadow-slate-100/70"><div className="flex items-start justify-between"><p className="text-sm font-medium text-slate-500">{label}</p><span className={`flex size-9 items-center justify-center rounded-xl ${colors[tint]}`}><Icon size={18} /></span></div><p className="mt-4 text-3xl font-semibold tracking-tight text-slate-900">{value}</p><p className="mt-1 text-xs text-slate-400">{detail}</p></article>
}

export default StatCard
