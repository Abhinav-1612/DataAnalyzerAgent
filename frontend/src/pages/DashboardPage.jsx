import { useCallback, useState } from 'react'
import { ArrowRight, Database, Layers, MessageSquareText, ShieldCheck, Upload } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { getHistory, getProfile, getQuestions } from '../services/api'
import { useWorkspace } from '../context/workspace'
import useResource from '../hooks/useResource'
import { analysisLink, number, percent } from '../utils/format'
import DashboardCard from '../components/DashboardCard'
import Waves from '../components/Waves'
import DatasetUpload from '../components/DatasetUpload'
import { AnalysisList, DatasetList } from '../components/WorkspaceLists'
import { Dialog, EmptyState, Heading, Panel, ResourceState } from '../components/UI'

export default function DashboardPage() {
  const { datasets, settings } = useWorkspace()
  const [uploadOpen, setUploadOpen] = useState(false)
  const navigate = useNavigate()
  const items = datasets.data || []
  const recent = items.slice(0, 5)
  const sampleIds = recent.map((item) => item.dataset_id).join(',')
  const latest = recent[0]?.dataset_id
  const history = useResource(useCallback((signal) => getHistory({ limit: 5 }, signal), []))
  const quality = useResource(useCallback(async (signal) => {
    if (!sampleIds) return []
    const ids = sampleIds.split(',')
    const records = await Promise.allSettled(ids.map((id) => getProfile(id, signal)))
    const loaded = records.flatMap((entry, i) => entry.status === 'fulfilled' ? [{ ...entry.value, id: ids[i] }] : [])
    if (!loaded.length) throw records[0].reason
    return loaded
  }, [sampleIds]))
  const suggestions = useResource(useCallback(async (signal) => latest ? (await getQuestions(latest, signal)).suggested_questions : [], [latest]))
  const profiles = quality.data || []
  const totalCells = profiles.reduce((sum, item) => sum + item.row_count * item.column_count, 0)
  const missing = profiles.reduce((sum, item) => sum + item.missing_value_count, 0)
  const duplicates = profiles.reduce((sum, item) => sum + item.duplicate_row_count, 0)

  function uploaded(item) {
    setUploadOpen(false)
    navigate('/datasets/' + item.dataset_id)
  }

  return <div className="page-stack dashboard-page">
    <Heading title="Dashboard">
      <button type="button" className="button primary" onClick={() => setUploadOpen(true)}><Upload size={17} /> Upload dataset</button>
    </Heading>
    <section className="welcome-grid">
      <div className="welcome-card">
        <Waves compact />
        <div className="welcome-copy">
          <h2>Welcome, <span>{settings.name.trim().split(/\s+/)[0] || 'Analyst'}</span></h2>
          <p>{latest ? 'Pick up a recent analysis or explore a new question.' : 'Upload your first spreadsheet to see your charts and check for missing data.'}</p>
          <div className="welcome-actions">
            <Link className="button primary" to={analysisLink(latest)}>Start an analysis <ArrowRight size={16} /></Link>
            {!!profiles.length && <a className="text-link" href="#quality-snapshot">Explore quality ↓</a>}
          </div>
        </div>
      </div>
      <Panel title="Quick upload" className="quick-panel">
        <DatasetUpload compact onUploaded={uploaded} />
      </Panel>
    </section>
    <div className="dashboard-metrics">
      <DashboardCard title="Datasets" value={number(datasets.data?.length)} note="Available in this workspace" icon={Database} />
      <DashboardCard title="Data completeness" value={totalCells ? percent(100 * (totalCells - missing) / totalCells) : '—'}
        note={profiles.length === 1 ? 'Across 1 recent dataset' : profiles.length ? 'Across ' + profiles.length + ' recent datasets' : 'Upload a dataset to measure'} icon={ShieldCheck} tone="mint" />
      <DashboardCard title="Missing cells" value={profiles.length ? number(missing) : '—'} note="In the recent dataset profiles" icon={Database} tone="amber" />
      <DashboardCard title="Duplicate rows" value={profiles.length ? number(duplicates) : '—'} note="In the recent dataset profiles" icon={Layers} tone="violet" />
    </div>
    {quality.error && <Panel title="Quality summary"><ResourceState resource={quality}>{() => null}</ResourceState></Panel>}
    <div className="dashboard-lists">
      <Panel title="Recent datasets" action={<Link className="text-link" to="/datasets">View all <ArrowRight size={15} /></Link>}>
        <ResourceState resource={datasets}>{() => <DatasetList items={recent} compact />}</ResourceState>
      </Panel>
      <Panel title="Recent analyses" action={<Link className="text-link" to="/history">View history <ArrowRight size={15} /></Link>}>
        <ResourceState resource={history}>{(entries) => <AnalysisList items={entries} />}</ResourceState>
      </Panel>
    </div>
    {!!profiles.length && <QualitySnapshot profiles={profiles} datasets={recent} />}
    <Panel title="Suggested questions" description={latest ? 'Based on ' + recent[0].name : 'Questions are generated from your dataset profile.'}>
      <ResourceState resource={suggestions}>{(questions) => questions.length > 0
        ? <div className="suggestion-grid">{questions.slice(0, 4).map((item) =>
          <Link key={item.question} className="suggestion" to={analysisLink(latest, null, item.question)}>
            <MessageSquareText size={18} /> <span>{item.question}</span><ArrowUpRightIcon />
          </Link>)}</div>
        : <EmptyState compact icon={MessageSquareText} title="No suggested questions yet" description="Upload a dataset to get questions based on its columns." />}</ResourceState>
    </Panel>
    {uploadOpen && <Dialog title="Upload dataset" close={() => setUploadOpen(false)}><DatasetUpload onUploaded={uploaded} /></Dialog>}
  </div>
}

function QualitySnapshot({ profiles, datasets }) {
  const [duplicates, setDuplicates] = useState(false)
  return <div id="quality-snapshot" tabIndex={-1}>
    <Panel title="Dataset quality" className="quality-snapshot"
      description={duplicates ? 'Share of rows that repeat an earlier row.' : 'Share of cells that contain a value.'}
      action={<div className="quality-options" role="group" aria-label="Quality metric">
        <button aria-pressed={!duplicates} onClick={() => setDuplicates(false)}>Completeness</button>
        <button aria-pressed={duplicates} onClick={() => setDuplicates(true)}>Duplicates</button>
      </div>}>
      {profiles.map(profile => {
        const item = datasets.find(dataset => dataset.dataset_id === profile.id)
        if (!item) return null
        const total = duplicates ? profile.row_count : profile.row_count * profile.column_count
        const count = duplicates ? profile.duplicate_row_count : total - profile.missing_value_count
        const rate = total ? count / total * 100 : null
        return <Link className="snapshot-row" key={profile.id} to={'/datasets/' + profile.id + '/quality'}>
          <span><strong>{item.name || item.original_filename}</strong>
            <small>{number(count)} of {number(total)} {duplicates ? 'rows repeated' : 'cells filled'}</small></span>
          <span className="quality-track" aria-hidden="true"><span style={{ width: (rate ?? 0) + '%' }} /></span>
          <strong>{rate === null ? '—' : percent(rate)}</strong><ArrowRight size={16} />
        </Link>
      })}
    </Panel>
  </div>
}

function ArrowUpRightIcon() {
  return <ArrowRight size={15} className="suggestion-arrow" />
}
