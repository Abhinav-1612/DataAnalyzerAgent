import { useCallback, useState } from 'react'
import { ArrowLeft, ArrowRight, Database, FileSpreadsheet, Layers3, RefreshCw, ShieldCheck, Sparkles, Trash2 } from 'lucide-react'
import { Link, Navigate, NavLink, useNavigate, useParams } from 'react-router-dom'
import { deleteDataset, getDataset, getProfile, getSemantics, refreshSemantics } from '../services/api'
import useResource from '../hooks/useResource'
import { useWorkspace } from '../context/workspace'
import { analysisLink, bytes, date, label, number, percent } from '../utils/format'
import CleaningWorkspace from '../components/CleaningWorkspace'
import DashboardCard from '../components/DashboardCard'
import DatasetProfileCharts from '../components/DatasetProfileCharts'
import VisualizationGallery from '../components/VisualizationGallery'
import { ColumnProfile, DatasetPreview, DataQualityPanel } from '../components/DatasetDetails'
import { Dialog, EmptyState, ErrorState, Heading, Panel, ResourceState, StatusBadge } from '../components/UI'

const tabs = [
  ['overview', 'Overview'], ['preview', 'Data Preview'], ['columns', 'Column Analysis'],
  ['visualizations', 'Visualizations'],
  ['quality', 'Data Quality'], ['cleaning', 'Cleaning'], ['semantics', 'Semantic Insights'],
]

function SemanticInsights({ id }) {
  const load = useCallback((signal) => getSemantics(id, signal), [id])
  const resource = useResource(load)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function refresh() {
    setBusy(true)
    setError(null)
    try {
      await refreshSemantics(id)
      resource.reload()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  return <Panel title="Semantic insights" description="Candidate column roles, evidence, and questions supported by this dataset."
    action={<button type="button" className="button secondary small" disabled={busy} onClick={refresh}><RefreshCw size={15} /> {busy ? 'Refreshing…' : 'Refresh profile'}</button>}>
    {error && <ErrorState error={error} />}
    <ResourceState resource={resource}>{(semantics) => <>
      {semantics.columns.length > 0 ? <div className="semantics-list">
        {semantics.columns.map((column) => <details key={column.column_name}>
          <summary><strong>{column.column_name}</strong><span className="tag">{label(column.role)}</span><span className="confidence">{percent(column.confidence * 100)} confidence</span></summary>
          <div className="semantic-body"><p>{column.semantic_meaning}</p>
            <ul>{column.evidence.map((evidence) => <li key={evidence}>{evidence}</li>)}</ul>
            <div className="chip-list">{column.roles.filter((role) => role !== column.role).map((role) => <span className="tag" key={role}>{label(role)}</span>)}</div>
          </div>
        </details>)}
      </div> : <EmptyState title="No semantic columns" />}
      {!!semantics.suggested_questions.length && <div className="sample-block"><h3>Suggested questions</h3>
        <div className="suggestion-grid">{semantics.suggested_questions.slice(0, 8).map((item) =>
          <Link key={item.question} className="suggestion" to={analysisLink(id, null, item.question)}><Sparkles size={16} /><span>{item.question}</span><ArrowRight size={15} /></Link>
        )}</div>
      </div>}
    </>}</ResourceState>
  </Panel>
}

function DatasetContent({ original, tab }) {
  const [dataset, setDataset] = useState(original)
  const { datasets } = useWorkspace()
  const navigate = useNavigate()
  const id = dataset.dataset_id
  const profile = useResource(useCallback((signal) => getProfile(id, signal), [id]), dataset.current_version)
  const [confirm, setConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(null)
  const root = '/datasets/' + id

  function changed(version, counts) {
    setDataset((current) => ({ ...current, current_version: version, row_count: counts?.rows ?? current.row_count, column_count: counts?.columns ?? current.column_count }))
    datasets.reload()
  }

  async function remove() {
    setDeleting(true)
    setDeleteError(null)
    try {
      await deleteDataset(id)
      datasets.reload()
      navigate('/datasets')
    } catch (error) {
      setDeleteError(error)
    } finally {
      setDeleting(false)
    }
  }

  return <div className="page-stack">
    <Link className="text-link back-link" to="/datasets"><ArrowLeft size={16} /> My datasets</Link>
    <Heading title={dataset.name} description={dataset.original_filename + ' · Version ' + dataset.current_version}>
      {dataset.processing_status !== 'ready' && <StatusBadge status={dataset.processing_status} />}
      <Link className="button primary" to={analysisLink(id)}><Sparkles size={17} /> Ask your data</Link>
    </Heading>
    <nav className="tab-list" aria-label="Dataset sections">
      {tabs.map(([key, title]) => <NavLink key={key} end to={root + '/' + key} className={({ isActive }) => isActive ? 'tab active' : 'tab'}>{title}</NavLink>)}
    </nav>
    {tab === 'overview' && <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <DashboardCard title="Rows" value={number(dataset.row_count)} note="Records in this version" icon={Database} />
        <DashboardCard title="Columns" value={number(dataset.column_count)} note="Fields in this version" icon={Layers3} />
        <DashboardCard title="Completeness" value={percent(profile.data?.data_completeness_percentage)} note="Share of non-missing cells" icon={ShieldCheck} tone="mint" />
        <DashboardCard title="Original size" value={bytes(dataset.file_size_bytes)} note={date(dataset.uploaded_at)} icon={FileSpreadsheet} />
      </div>
      <ResourceState resource={profile}>{(value) => <>
        <VisualizationGallery id={id} version={dataset.current_version} compact />
        <DatasetProfileCharts profile={value} version={dataset.current_version} />
        <DataQualityPanel profile={value} compact />
      </>}</ResourceState>
      <Panel title="Dataset file"><dl className="fact-grid">
        <div><dt>Filename</dt><dd>{dataset.original_filename}</dd></div><div><dt>Uploaded</dt><dd>{date(dataset.uploaded_at)}</dd></div>
        <div><dt>Current version</dt><dd>{dataset.current_version}</dd></div>
      </dl><div className="panel-actions"><button type="button" className="button danger" onClick={() => setConfirm(true)}><Trash2 size={16} /> Delete dataset</button></div></Panel>
    </>}
    {tab === 'preview' && <DatasetPreview key={id + ':' + dataset.current_version} id={id} />}
    {tab === 'columns' && <ResourceState resource={profile}>{(value) => <ColumnProfile columns={value.columns} />}</ResourceState>}
    {tab === 'quality' && <ResourceState resource={profile}>{(value) => <DataQualityPanel profile={value} />}</ResourceState>}
    {tab === 'cleaning' && <CleaningWorkspace id={id} version={dataset.current_version} onChanged={changed} />}
    {tab === 'semantics' && <SemanticInsights key={id + ':' + dataset.current_version} id={id} />}
    {tab === 'visualizations' && <VisualizationGallery id={id} version={dataset.current_version} />}
    {confirm && <Dialog title="Delete dataset?" close={() => { if (!deleting) setConfirm(false) }}>
      <p className="muted">This permanently removes {dataset.name}, its saved versions, and its analyses.</p>
      {deleteError && <ErrorState error={deleteError} />}
      <div className="panel-actions"><button type="button" className="button secondary" disabled={deleting} onClick={() => setConfirm(false)}>Cancel</button>
        <button type="button" className="button danger filled" disabled={deleting} onClick={remove}>{deleting ? 'Deleting…' : 'Delete dataset'}</button></div>
    </Dialog>}
  </div>
}

export default function DatasetPage() {
  const { id, tab } = useParams()
  const resource = useResource(useCallback((signal) => getDataset(id, signal), [id]))
  if (!tabs.some(([key]) => key === tab)) return <Navigate to={'/datasets/' + id + '/overview'} replace />
  return <ResourceState resource={resource}>{(dataset) => <DatasetContent key={dataset.dataset_id} original={dataset} tab={tab} />}</ResourceState>
}
