import { Link } from 'react-router-dom'

function NotFoundPage() {
  return <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center"><h1 className="text-2xl font-semibold">Page not found</h1><p className="mt-2 text-sm text-slate-500">That workspace page is not available yet.</p><Link className="mt-5 inline-block text-sm font-semibold text-indigo-600" to="/">Return to overview</Link></div>
}

export default NotFoundPage
