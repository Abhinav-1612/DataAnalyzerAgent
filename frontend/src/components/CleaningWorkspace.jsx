import { useCallback, useState } from 'react'
import { Check, ClipboardCheck, Eye, History, RotateCcw, X } from 'lucide-react'
import { applyCleaning, getCleaning, getCleaningHistory, previewCleaning } from '../services/api'
import useResource from '../hooks/useResource'
import { date, label, number } from '../utils/format'
import { EmptyState, ErrorState, Panel, ResourceState } from './UI'
import ResultTable from './ResultTable'

export function CleaningRecommendation({ item, checked, toggle, disabled }) {
  return <label className="recommendation">
    <input type="checkbox" checked={checked} onChange={toggle} disabled={disabled} aria-label={'Select ' + label(item.recommended_action) + ' for ' + (item.column || 'dataset')} />
    <span className="recommendation-body"><strong>{label(item.recommended_action)}</strong>
      <span className="recommendation-meta">{label(item.issue)} · {item.column || 'Whole dataset'} · {number(item.affected_records)} affected</span>
      <span className="muted">{item.reason}</span></span>
    <span className={'risk-pill risk-' + item.risk}>{label(item.risk)} risk</span>
  </label>
}

function CleaningPreview({ preview, restore, busy, reject, approve }) {
  return <Panel title={restore ? 'Review restore' : 'Review cleaning preview'} description="Review the proposed changes before applying them.">
    <ResultTable caption="Cleaning comparison" rows={['rows', 'columns', 'missing_cells', 'duplicate_rows'].map((key) => ({
      metric: label(key), before: preview.comparison.before[key], after: preview.comparison.after[key],
    }))} />
    {!!preview.operations?.length && <div className="change-list">{preview.operations.map((operation, index) => <details key={index}>
      <summary>{label(operation.action)}{operation.column ? ' · ' + operation.column : ''}{operation.treatment ? ' · ' + label(operation.treatment) : ''}{operation.affected_records == null ? '' : ' · ' + number(operation.affected_records) + ' affected'}{operation.matched_records ? ' · ' + number(operation.matched_records) + ' matched' : ''}</summary>
      <div className="before-after">
        <div><h3>Before</h3><ResultTable rows={(operation.before || []).map((row) => ({ 'Row index': row.row_index, ...row.values }))} /></div>
        <div><h3>After</h3><ResultTable rows={(operation.after || []).map((row) => ({ 'Row index': row.row_index, ...row.values }))} /></div>
      </div>
    </details>)}</div>}
    {preview.has_changes === false && <p className="muted inline-note">This preview has no dataset changes to apply.</p>}
    <div className="panel-actions">
      <button type="button" className="button secondary" disabled={busy} onClick={reject}><X size={16} /> {preview.has_changes === false ? 'Close preview' : 'Reject preview'}</button>
      {preview.has_changes !== false && <button type="button" className="button primary" disabled={busy} onClick={approve}><Check size={17} />{busy ? 'Applying…' : restore ? 'Approve and restore' : 'Approve and apply'}</button>}
    </div>
  </Panel>
}

export default function CleaningWorkspace({ id, version, onChanged }) {
  const load = useCallback((signal) => getCleaning(id, signal), [id])
  const loadHistory = useCallback((signal) => getCleaningHistory(id, signal), [id])
  const recommendations = useResource(load, version)
  const history = useResource(loadHistory, version)
  const [picked, setPicked] = useState([])
  const [review, setReview] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState('')

  async function prepare(operations) {
    setError(null)
    setNotice('')
    setBusy('preview')
    try {
      const plan = { operations, sample_limit: 5 }
      setReview({ plan, preview: await previewCleaning(id, plan) })
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy('')
    }
  }

  async function approve() {
    setBusy('apply')
    setError(null)
    try {
      const result = await applyCleaning(id, { ...review.plan, approved: true, preview_token: review.preview.preview_token })
      setReview(null)
      setPicked([])
      setNotice('Saved dataset version ' + result.version + '.')
      onChanged(result.version, result.comparison?.after)
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy('')
    }
  }

  return <div className="page-stack">
    {error && <ErrorState error={error} />}
    {notice && <div role="status" className="success-state"><Check size={18} />{notice}</div>}
    {review ? <CleaningPreview preview={review.preview} restore={review.plan.operations[0].action === 'revert_original'}
      busy={busy === 'apply'} reject={() => { setReview(null); setNotice('Preview rejected.'); setError(null) }} approve={approve} />
      : <Panel title="Cleaning recommendations" description="Select operations to preview before applying them.">
        <ResourceState resource={recommendations}>{(report) => report.recommendations.length ? <>
          <div className="recommendation-list">{report.recommendations.map((item, index) => <CleaningRecommendation
            key={index} item={item} checked={picked.includes(index)} disabled={!!busy}
            toggle={() => setPicked((old) => old.includes(index) ? old.filter((value) => value !== index) : [...old, index])} />)}</div>
          <div className="panel-actions"><span className="muted">{picked.length} selected</span>
            <button type="button" className="button primary" disabled={!picked.length || picked.length > 30 || !!busy}
              onClick={() => prepare(picked.map((index) => report.recommendations[index].operation))}>
              <Eye size={17} />{busy === 'preview' ? 'Preparing…' : 'Preview changes'}
            </button>
          </div>
          {picked.length > 30 && <p className="muted">Choose at most 30 operations per version.</p>}
        </> : <EmptyState title="No cleaning recommendations" description="The current rules found no issues that require a change." icon={ClipboardCheck} compact />}</ResourceState>
      </Panel>}
    <Panel title="Version history" description="Each approved change creates a new version." action={version > 1 && !review &&
        <button type="button" className="button secondary small" disabled={!!busy} onClick={() => prepare([{ action: 'revert_original' }])}><RotateCcw size={15} /> Preview restore</button>}>
      <ResourceState resource={history}>{(record) => <div className="workspace-list">
        {[...record.versions].reverse().map((entry) => <div className="workspace-row" key={entry.version}>
          <span className="row-icon"><History size={18} /></span>
          <span className="row-text"><strong>Version {entry.version}{entry.version === record.current_version ? ' · Current' : ''}</strong>
            <small>{entry.operations?.length ? entry.operations.map((operation) => label(operation.action)).join(', ') : 'Original upload'}</small></span>
          <span className="row-date">{date(entry.created_at)}</span>
        </div>)}
      </div>}</ResourceState>
    </Panel>
  </div>
}
