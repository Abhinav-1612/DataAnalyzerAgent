import { useEffect, useRef } from 'react'
import { AlertCircle, Database, X } from 'lucide-react'
import { errorMessage } from '../services/api'
import { label } from '../utils/format'

export function Heading({ title, description, children }) {
  return <div className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children && <div className="page-actions">{children}</div>}</div>
}

export function Panel({ title, description, action, children, className = '' }) {
  return <section className={'panel ' + className}>
    {(title || action) && <div className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>}
    {children}
  </section>
}

export function StatusBadge({ status }) {
  const tone = ['completed', 'ready', 'healthy', 'passed'].includes(status) ? 'good'
    : ['failed', 'unhealthy', 'degraded'].includes(status) ? 'bad'
    : ['pending', 'queued', 'running', 'waiting', 'needs_clarification'].includes(status) ? 'active' : 'neutral'
  return <span className={'status-pill ' + tone}><span />{label(status || 'Unknown')}</span>
}

export function EmptyState({ title, description, icon: Icon = Database, children, compact = false }) {
  return <div className={'empty-state ' + (compact ? 'compact' : '')}>
    <span className="empty-icon"><Icon size={21} /></span><h3>{title}</h3>
    {description && <p>{description}</p>}{children}
  </div>
}

export function ErrorState({ error, retry }) {
  return <div role="alert" className="error-state"><AlertCircle size={18} />
    <div><strong>Something went wrong</strong><p>{errorMessage(error)}</p></div>
    {retry && <button type="button" onClick={retry} className="button secondary small">Try again</button>}
  </div>
}

export function LoadingSkeleton({ rows = 3, label: message = 'Loading' }) {
  return <div className="skeleton-stack" role="status" aria-label={message}>
    {Array.from({ length: rows }, (_, index) => <span key={index} />)}
  </div>
}

export function ResourceState({ resource, children }) {
  if (resource.loading) return <LoadingSkeleton />
  if (resource.error) return <ErrorState error={resource.error} retry={resource.reload} />
  return children(resource.data)
}

export function Dialog({ title, close, children }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} className="dialog" aria-label={title} onCancel={(event) => { event.preventDefault(); close() }}
    onClick={(event) => { if (event.target === ref.current) close() }}>
    <div className="dialog-inner"><div className="panel-heading"><h2>{title}</h2>
      <button type="button" className="icon-button" aria-label="Close dialog" onClick={close}><X size={19} /></button>
    </div>{children}</div>
  </dialog>
}
