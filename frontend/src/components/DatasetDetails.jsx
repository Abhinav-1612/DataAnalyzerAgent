import { useCallback, useState } from 'react'
import { ChevronLeft, ChevronRight, Info } from 'lucide-react'
import { getPreview } from '../services/api'
import useResource from '../hooks/useResource'
import { cell, number, percent } from '../utils/format'
import { EmptyState, Panel, ResourceState } from './UI'
import ResultTable from './ResultTable'

const PAGE_SIZE = 25

export function DatasetPreview({ id }) {
  const [offset, setOffset] = useState(0)
  const [search,setSearch] = useState('')
  const [query,setQuery] = useState('')
  const load = useCallback((signal) => getPreview(id, offset, PAGE_SIZE, signal,query), [id, offset, query])
  const resource = useResource(load)
  return <Panel title="Data preview" description="Values from the current dataset version.">
    <ResourceState resource={resource}>{(preview) => <>
      <form className="button-row" onSubmit={e => {e.preventDefault();setOffset(0);setQuery(search.trim())}}>
        <label className="field">Search dataset<input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <button className="button secondary small">Search</button>
        {query && <button type="button" className="text-link" onClick={() => {setOffset(0);setSearch('');setQuery('')}}>Clear search</button>}
      </form>
      <ResultTable columns={preview.columns} rows={preview.data} caption="Dataset preview" />
      <div className="table-footer"><span>{preview.returned_rows ? number(preview.offset + 1) + '–' + number(preview.offset + preview.returned_rows) : '0'} of {number(preview.total_rows)} rows</span>
        <div className="flex gap-2">
          <button type="button" className="button secondary small" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}><ChevronLeft size={16} /> Previous</button>
          <button type="button" className="button secondary small" disabled={offset + PAGE_SIZE >= preview.total_rows} onClick={() => setOffset(offset + PAGE_SIZE)}>Next <ChevronRight size={16} /></button>
        </div>
      </div>
    </>}</ResourceState>
  </Panel>
}

export function ColumnProfile({ columns = [] }) {
  const [selected, setSelected] = useState('')
  const current = columns.find((column) => column.column_name === selected) || columns[0]
  if (!current) return <EmptyState title="No column profiles" description="This version has no column statistics." />
  const measures = [
    ['Missing', number(current.missing_count) + ' · ' + percent(current.missing_percentage)],
    ['Unique values', number(current.unique_count)], ['Minimum', cell(current.minimum)], ['Maximum', cell(current.maximum)],
    ['Mean', number(current.mean)], ['Median', number(current.median)], ['Standard deviation', number(current.standard_deviation)],
    ['Potential outliers', number(current.potential_outliers?.count)],
  ]
  return <Panel title="Column analysis" description="Inspect inferred types, values, and distributions."
    action={<label className="field-label inline-field">Column<select value={current.column_name} onChange={(event) => setSelected(event.target.value)}>
      {columns.map((column) => <option key={column.column_name} value={column.column_name}>{column.column_name}</option>)}
    </select></label>}>
    <div className="column-header"><h3>{current.column_name}</h3><span className="tag">{current.data_type}</span></div>
    <dl className="fact-grid">{measures.map(([term, value]) => <div key={term}><dt>{term}</dt><dd>{value}</dd></div>)}</dl>
    {current.sample_values?.length > 0 && <div className="sample-block"><h3>Sample values</h3><div className="chip-list">{current.sample_values.map((item, index) =>
      <span className="tag wrap-text" key={index}>{cell(item)}</span>
    )}</div></div>}
    {current.category_frequencies?.length > 0 && <div className="sample-block"><h3>Category frequencies</h3><ResultTable rows={current.category_frequencies} /></div>}
  </Panel>
}

export function DataQualityPanel({ profile, compact = false }) {
  const missing = [...(profile.columns || [])].filter((item) => item.missing_count > 0).sort((left, right) => right.missing_count - left.missing_count)
  return <Panel title="Data quality" description="Computed from the current dataset version.">
    <dl className="fact-grid quality-metrics">
      <div><dt>Completeness</dt><dd>{percent(profile.data_completeness_percentage)}</dd></div>
      <div><dt>Missing cells</dt><dd>{number(profile.missing_value_count)}</dd></div>
      <div><dt>Duplicate rows</dt><dd>{number(profile.duplicate_row_count)}</dd></div>
    </dl>
    {!compact && <div className="sample-block"><h3>Missing values by column</h3>
      {missing.length ? <div className="quality-list">{missing.map((item) => <div className="quality-row" key={item.column_name}>
        <span className="wrap-text">{item.column_name}</span><progress max="100" value={item.missing_percentage} aria-label={item.column_name + ' missing percentage'} />
        <strong>{percent(item.missing_percentage)}</strong>
      </div>)}</div> : <p className="muted inline-note"><Info size={16} /> No missing cells were detected.</p>}
    </div>}
  </Panel>
}
