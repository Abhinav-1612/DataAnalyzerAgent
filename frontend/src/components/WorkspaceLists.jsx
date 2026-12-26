import { ArrowUpRight, FileSpreadsheet, MessageSquareText } from 'lucide-react'
import { Link } from 'react-router-dom'
import { analysisLink, bytes, date, number } from '../utils/format'
import { EmptyState, StatusBadge } from './UI'

export function DatasetList({ items, compact = false }) {
  if (!items.length) return <EmptyState title="No datasets yet" description="Upload a CSV or Excel file to start exploring." compact />
  return <div className="workspace-list">
    {items.map((item) => <Link key={item.dataset_id} className="workspace-row" to={'/datasets/' + item.dataset_id}>
      <span className="row-icon"><FileSpreadsheet size={19} /></span>
      <span className="row-text"><strong>{item.name || item.original_filename}</strong>
        <small>{number(item.row_count)} rows · {number(item.column_count)} columns{compact ? '' : ' · ' + bytes(item.file_size_bytes)}</small></span>
      <span className="row-date">{date(item.uploaded_at)}</span><ArrowUpRight className="row-arrow" size={16} />
    </Link>)}
  </div>
}

export function AnalysisList({ items, reports = false }) {
  if (!items.length) return <EmptyState icon={MessageSquareText} title={reports ? 'No completed reports' : 'No analysis history yet'}
    description={reports ? 'A completed analysis is available here as a report.' : 'Your saved questions and results will appear here.'} compact />
  return <div className="workspace-list">
    {items.map((item) => {
      const link = item.status === 'completed' || reports ? '/reports/' + item.dataset_id + '/' + item.execution_id
        : analysisLink(item.dataset_id, item.conversation_id)
      return <Link key={item.execution_id} className="workspace-row" to={link}>
        <span className="row-icon violet"><MessageSquareText size={18} /></span>
        <span className="row-text"><strong>{item.question || 'Dataset analysis'}</strong>
          <small>{item.dataset_name} · {date(item.created_at)}</small></span>
        <StatusBadge status={item.status} /><ArrowUpRight className="row-arrow" size={16} />
      </Link>
    })}
  </div>
}
