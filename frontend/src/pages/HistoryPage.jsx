import { useCallback, useState } from 'react'
import { Search } from 'lucide-react'
import { AnalysisList } from '../components/WorkspaceLists'
import { EmptyState, Heading, Panel, ResourceState } from '../components/UI'
import useResource from '../hooks/useResource'
import { getHistory } from '../services/api'

export default function HistoryPage({ reports = false }) {
  const [filter, setFilter] = useState('')
  const history = useResource(useCallback((signal) => getHistory({ limit: 50 }, signal), []))
  const query = filter.trim().toLowerCase()
  return <div className="page-stack">
    <Heading title={reports ? 'Reports' : 'Analysis history'}
      description={reports ? 'Open, download, and share the results of completed analyses.' : 'Review saved questions and return to a conversation.'} />
    <Panel title={reports ? 'Completed analyses' : 'Recent analyses'} action={
      <label className="search-field"><Search size={17} /><input value={filter} onChange={(event) => setFilter(event.target.value)}
        type="search" aria-label="Search analyses" placeholder="Search analyses" /></label>
    }>
      <ResourceState resource={history}>{(items) => {
        const visible = items.filter((item) => (!reports || item.status === 'completed')
          && [item.question, item.dataset_name].some((value) => value?.toLowerCase().includes(query)))
        return query && !visible.length
          ? <EmptyState compact title="No matching analyses" description="Search for a different question or dataset." />
          : <AnalysisList items={visible} reports={reports} />
      }}</ResourceState>
    </Panel>
  </div>
}
