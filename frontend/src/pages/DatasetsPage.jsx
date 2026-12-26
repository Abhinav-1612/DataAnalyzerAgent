import { useState } from 'react'
import { Search, Upload } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useWorkspace } from '../context/workspace'
import DatasetUpload from '../components/DatasetUpload'
import { DatasetList } from '../components/WorkspaceLists'
import { Dialog, EmptyState, Heading, Panel, ResourceState } from '../components/UI'

export default function DatasetsPage() {
  const { datasets } = useWorkspace()
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  return <div className="page-stack">
    <Heading title="My datasets" description="Inspect, clean, and analyze the files in your workspace.">
      <button type="button" className="button primary" onClick={() => setOpen(true)}><Upload size={17} /> Upload dataset</button>
    </Heading>
    <Panel title="Datasets" action={<label className="search-field"><Search size={16} /><input type="search" placeholder="Search datasets" aria-label="Search datasets" value={query} onChange={(event) => setQuery(event.target.value)} /></label>}>
      <ResourceState resource={datasets}>{(items) => {
        const filtered = items.filter((item) => [item.name, item.original_filename].some((value) => value?.toLowerCase().includes(query.toLowerCase().trim())))
        return filtered.length || !query ? <DatasetList items={filtered} /> : <EmptyState title="No matching datasets" description="Try another filename." />
      }}</ResourceState>
    </Panel>
    {open && <Dialog title="Upload dataset" close={() => setOpen(false)}><DatasetUpload onUploaded={(item) => navigate('/datasets/' + item.dataset_id)} /></Dialog>}
  </div>
}
