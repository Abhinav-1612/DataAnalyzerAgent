import { useCallback, useState } from 'react'
import { Activity, ArrowRight, ChartNoAxesCombined, Database, MessageSquareText, ShieldCheck, Sparkles, Upload } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { getHistory, getProfile, getQuestions } from '../services/api'
import { useWorkspace } from '../context/workspace'
import useResource from '../hooks/useResource'
import { analysisLink, number, percent } from '../utils/format'
import DashboardCard from '../components/DashboardCard'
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
    const records = await Promise.allSettled(sampleIds.split(',').map((id) => getProfile(id, signal)))
    const loaded = records.filter((entry) => entry.status === 'fulfilled').map((entry) => entry.value)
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

  return <div className="page-stack">
    <Heading title="Dashboard" description="Manage datasets and explore answers backed by your data.">
      <button type="button" className="button primary" onClick={() => setUploadOpen(true)}><Upload size={17} /> Upload dataset</button>
    </Heading>
    <section className="welcome-grid">
      <div className="welcome-card">
        <span className="welcome-mark"><ChartNoAxesCombined size={24} /></span>
        <h2>Welcome, {settings.name.split(' ')[0]}.</h2>
        <p>Bring a dataset into your workspace, check its quality, and ask questions in plain English.</p>
        <Link className="button primary" to={analysisLink(latest)}><Sparkles size={17} /> Start an analysis <ArrowRight size={15} /></Link>
      </div>
      <Panel title="Quick upload" description="Start with a file from your computer." className="quick-panel">
        <DatasetUpload compact onUploaded={uploaded} />
      </Panel>
    </section>
    <div className="dashboard-metrics grid sm:grid-cols-2 xl:grid-cols-4 gap-4">
      <DashboardCard title="Datasets" value={number(datasets.data?.length)} note="Available in this workspace" icon={Database} />
      <DashboardCard title="Data completeness" value={totalCells ? percent(100 * (totalCells - missing) / totalCells) : '—'}
        note={profiles.length ? 'Across ' + profiles.length + ' recent datasets' : 'Upload a dataset to measure'} icon={ShieldCheck} tone="mint" />
      <DashboardCard title="Missing cells" value={profiles.length ? number(missing) : '—'} note="In the recent dataset profiles" icon={Activity} tone="amber" />
      <DashboardCard title="Duplicate rows" value={profiles.length ? number(duplicates) : '—'} note="In the recent dataset profiles" icon={ChartNoAxesCombined} />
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
    <Panel title="Suggested questions" description={latest ? 'Based on ' + recent[0].name : 'Questions are generated from your dataset profile.'}>
      <ResourceState resource={suggestions}>{(questions) => questions.length > 0
        ? <div className="suggestion-grid">{questions.slice(0, 4).map((item) =>
          <Link key={item.question} className="suggestion" to={analysisLink(latest, null, item.question)}>
            <MessageSquareText size={18} /> <span>{item.question}</span><ArrowUpRightIcon />
          </Link>)}</div>
        : <EmptyState compact icon={Sparkles} title="No suggested questions yet" description="Upload a dataset to get questions based on its columns." />}</ResourceState>
    </Panel>
    {uploadOpen && <Dialog title="Upload dataset" close={() => setUploadOpen(false)}><DatasetUpload onUploaded={uploaded} /></Dialog>}
  </div>
}

function ArrowUpRightIcon() {
  return <ArrowRight size={15} className="suggestion-arrow" />
}
