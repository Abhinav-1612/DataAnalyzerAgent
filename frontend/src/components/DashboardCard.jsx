export default function DashboardCard({ title, value, note, icon: Icon, tone = '' }) {
  return <article className="metric-card">
    <div className="metric-top"><span>{title}</span><span className={'metric-icon ' + tone}><Icon size={18} /></span></div>
    <strong>{value}</strong><small>{note}</small>
  </article>
}
