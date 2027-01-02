import { useCallback, useState } from 'react'
import { Link } from 'react-router-dom'
import useResource from '../hooks/useResource'
import { gallery, openView, renderView, savedViews, saveView, errorMessage } from '../services/api'
import ChartRenderer from './ChartRenderer'
import { Dialog, Panel, ResourceState } from './UI'

function download(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function exportRows(rows) {
  const fields = Object.keys(rows[0] || {})
  const quote = value => {
    const text = typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? '')
    const safe = typeof value !== 'number' && /^[\s]*[=+@-]/.test(text) ? "'" + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }
  const lines = [fields, ...rows.map(r => fields.map(f => r[f]))]
  download(new Blob([lines.map(line => line.map(quote).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }), 'chart-results.csv')
}

function Select({ label, value, choices, change }) {
  return <label className="field">{label}<select value={value} onChange={e => change(e.target.value)}>
    {choices.map(option => <option key={option} value={option}>{option || 'None'}</option>)}
  </select></label>
}

function Editor({ initial, fields, apply }) {
  const [draft, set] = useState(initial)
  const update = patch => set(current => ({ ...current, ...patch }))
  const measures = Object.keys(fields).filter(k => fields[k] === 'numerical_measure')
  const groups = Object.keys(fields).filter(k => ['categorical_dimension', 'boolean', 'geographic_dimension'].includes(fields[k]) || initial.group_by?.includes(k))
  const group = draft.group_by?.[0] || ''
  const op = draft.operation
  const [filters, setFilters] = useState(initial.filters || [])
  const edit = (index, patch) => setFilters(filters.map((f, i) => i === index ? { ...f, ...patch } : f))
  const charts = { distribution: ['histogram', 'box','violin','density','ecdf'],
    group_aggregate: draft.group_by?.length === 2 ? ['grouped_bar','heatmap',...(['sum','count_rows'].includes(draft.aggregation) ? ['stacked_bar','percent_stacked_bar'] : [])] :
      ['bar', 'horizontal_bar',...(['sum','count_rows'].includes(draft.aggregation) ? ['pie','donut','treemap'] : []),...(draft.aggregation === 'sum' ? ['waterfall'] : [])],
    time_series: ['line', 'area',...(group && ['sum','count_rows'].includes(draft.aggregation) ? ['stacked_area'] : [])],
    correlation: ['scatter', 'heatmap'], correlation_matrix: ['correlation_heatmap','pairwise','bubble'], points: draft.visualization === 'map' ? ['map'] : ['pairwise','bubble','correlation_heatmap'], missingness:['bar','horizontal_bar'] }
  return <form className="page-stack" onSubmit={e => { e.preventDefault(); apply({ ...draft, filters }) }}>
    {op === 'group_aggregate' ? <Select label="Measure" value={draft.metric || ''} choices={['',...measures]}
      change={metric => update({metric,aggregation:metric ? 'mean' : 'count_rows',visualization:'auto'})} />
      : draft.metric && <Select label="Measure" value={draft.metric} choices={measures} change={metric => update({ metric })} />}
    {op === 'correlation' && <Select label="Comparison measure" value={draft.comparison_metric} choices={measures.filter(n => n !== draft.metric)} change={comparison_metric => update({ comparison_metric })} />}
    {['distribution', 'group_aggregate', 'time_series'].includes(op) && <Select label="Group by" value={group} choices={op === 'group_aggregate' ? groups : ['', ...groups]} change={v => update({ group_by: v ? [v] : [] })} />}
    {draft.aggregation && draft.metric && <Select label="Aggregation" value={draft.aggregation} choices={['mean', 'median', 'count', 'sum', 'min', 'max']} change={aggregation => update({ aggregation })} />}
    {op === 'group_aggregate' && <Select label="Split by" value={draft.group_by?.[1] || ''} choices={['',...groups.filter(n => n !== group)]}
      change={v => update({ group_by:v ? [group,v] : [group], visualization:'auto' })} />}
    {op === 'time_series' && <><Select label="Time column" choices={Object.keys(fields).filter(k => fields[k] === 'date_time')} value={draft.time_column} change={time_column => update({ time_column })} />
      <Select label="Date grouping" choices={['day','month','quarter','year']} value={draft.time_grain} change={time_grain => update({ time_grain })} /></>}
    {op === 'points' && draft.visualization !== 'map' && draft.correlation_columns.map((n,i) => <Select key={i} label={['X measure','Y measure','Size or third measure','Fourth measure','Fifth measure'][i]} value={n} choices={measures.filter(m => m === n || !draft.correlation_columns.includes(m))} change={v => update({correlation_columns:draft.correlation_columns.map((k,j) => i === j ? v : k)})}/>)}
    <Select label="Chart type" value={draft.visualization || 'auto'} choices={[...(op === 'points' ? [] : ['auto']), ...(charts[op] || []), ...(op === 'group_aggregate' && draft.aggregation === 'count_rows' && draft.group_by?.length === 1 ? ['funnel'] : [])]} change={visualization => {
      if (['pairwise','bubble'].includes(visualization)) update({operation:'points',visualization,correlation_columns:draft.correlation_columns.slice(0,visualization === 'bubble' ? 3 : 5)})
      else if (visualization === 'correlation_heatmap' && op === 'points') update({operation:'correlation_matrix',visualization})
      else update({visualization})
    }} />
    {op === 'group_aggregate' && <><Select label="Sort by value" value={draft.sort?.direction || 'desc'} choices={['asc','desc']} change={direction => update({ sort: { field: 'result', direction } })} />
      <label className="field">Maximum groups<input type="number" required min="1" max="100" value={draft.limit ?? 10} onChange={e => update({ limit: Number(e.target.value) })} /></label></>}
    {filters.map((f,i) => <div className="button-row" key={i}>
      <Select label="Filter column" value={f.column} choices={Object.keys(fields)} change={column => edit(i,{ column, operator:'eq', value:'' })} />
      <Select label="Condition" value={f.operator} choices={['date_time','numerical_measure'].includes(fields[f.column]) ? ['eq','ne','gt','gte','lt','lte'] : ['eq','ne']} change={operator => edit(i,{ operator })} />
      <label className="field">Value<input required value={f.value} onChange={e => edit(i,{ value:e.target.value })}/></label>
      <button type="button" className="text-link" onClick={() => setFilters(filters.filter((_,j) => i !== j))}>Remove filter</button>
    </div>)}
    <div className="button-row"><button type="button" className="button secondary" disabled={filters.length >= 5} onClick={() => setFilters([...filters,{ column:Object.keys(fields)[0],operator:'eq',value:'' }])}>Add filter</button>
      <button className="button primary">Apply changes</button></div>
  </form>
}

function Card({ item, id, version, fields, refresh, copy }) {
  const [plan, setPlan] = useState(item.plan)
  const [title, setTitle] = useState(item.title)
  const [x, setX] = useState(item.x_label || '')
  const [y, setY] = useState(item.y_label || '')
  const [legend, setLegend] = useState(item.legend)
  const [mode, setMode] = useState('')
  const [notice, setNotice] = useState('')
  const request = useCallback(signal => item.snapshot && plan === item.plan ? Promise.resolve(item.snapshot) : renderView(id, version, plan, signal), [id, version, plan, item])
  const resource = useResource(request)
  const result = resource.data
  const shownTitle = title || result?.figure.layout.title?.text || 'Chart'
  const layout = { ...result?.figure.layout, title: { text: shownTitle.replaceAll('<','&lt;') } }
  if (legend !== undefined) layout.showlegend = legend
  for (const [axis,value] of [['xaxis',x],['yaxis',y]]) if (value) layout[axis] = { ...layout[axis], title:{ text:value.replaceAll('<','&lt;') } }
  const plot = result && <ChartRenderer chart={{ ...result.figure, layout }} execution={result.key} />
  const bookmark = { title:shownTitle, x_label:x, y_label:y, legend:layout.showlegend ?? false }
  async function save() {
    try { await saveView(id, version, { ...bookmark,key:result.key }); refresh(); setNotice('Saved to this dataset.') }
    catch (error) { setNotice(errorMessage(error)) }
  }
  const takeaway = result && <div className="chart-takeaway">
    {result.description && <p>{result.description}</p>}
    <p>{result.explanation}</p>
  </div>
  return <Panel title={shownTitle} description={[item.section,result?.figure.kind.replaceAll('_', ' '), 'Version ' + version].filter(Boolean).join(' · ')}>
    <ResourceState resource={resource}>{() => <>{takeaway}{plot}
      <details><summary>Calculation and coverage</summary><p>{result.definition}</p><p>{result.matched_rows} matching records</p>
        {result.notes.map((note,i) => <p key={i}>{note}</p>)}</details>
      <div className="button-row"><button className="text-link" onClick={() => setMode('expand')}>Expand</button>
        <button className="text-link" onClick={save}>Save chart</button><button className="text-link" onClick={() => exportRows(result.rows)}>Export CSV</button>
        <button className="text-link" onClick={() => download(new Blob([JSON.stringify({...result,figure:{...result.figure,layout}},null,2)],{type:'application/json'}),'chart-data.json')}>Export chart data</button>
        {copy && <button className="text-link" onClick={() => copy({ ...item,...bookmark,plan,title:title+' (copy)' })}>Duplicate</button>}</div></>}</ResourceState>
    {plan.filters?.length > 0 && <p>Filters: {plan.filters.map(f => f.column+' '+f.operator+' '+f.value).join(' AND ')}</p>}
    {!item.snapshot && <div className="button-row"><button className="text-link" onClick={() => setMode('edit')}>Customize</button>
      <button className="text-link" onClick={() => {setPlan(item.plan);setTitle(item.title);setX('');setY('');setLegend(undefined)}}>Restore default</button></div>}
    {notice && <p role="status">{notice}</p>}
    {mode && <Dialog title={mode === 'edit' ? 'Customize chart' : title} close={() => setMode('')}>
      {mode === 'expand' ? <>{takeaway}{plot}</> : <><div className="button-row">{[['Title',title,setTitle],['X-axis label',x,setX],['Y-axis label',y,setY]].map(([name,value,setter]) =>
        <label key={name} className="field">{name}<input maxLength={160} value={value} onChange={e => setter(e.target.value)} /></label>)}
        <label><input type="checkbox" checked={layout.showlegend ?? false} onChange={e => setLegend(e.target.checked)} /> Show legend</label></div>
        <Editor initial={plan} fields={fields} apply={next => {if (title === item.title && JSON.stringify(next) !== JSON.stringify(plan)) setTitle('');setPlan(next);setMode('')}} /></>}</Dialog>}
  </Panel>
}

export default function VisualizationGallery({ id, version, compact=false }) {
  const resource = useResource(useCallback(signal => gallery(id, signal), [id]), version)
  const saved = useResource(useCallback(signal => savedViews(id, signal), [id]))
  const [extra, setExtra] = useState([])
  const [section, setSection] = useState('All sections')
  const [wide, setWide] = useState(false)
  const [error, setError] = useState('')
  async function reopen(key) {
    try {
      const { snapshot, bookmark } = await openView(id,key)
      setExtra(list => [...list,{...bookmark, section:'Saved chart', snapshot,plan:snapshot.plan}])
    } catch (failure) {setError(errorMessage(failure))}
  }
  return <Panel title="Visualizations" action={compact && <Link className="text-link" to={'/datasets/'+id+'/visualizations'}>Explore gallery</Link>}>
    <ResourceState resource={resource}>{data => <><p className="muted">{data.candidates.length} suggested views for version {data.version}</p>
      {!data.candidates.length && <p>There are too few usable measurements or repeated categories for an analytical chart.</p>}
      {!compact && <><div className="button-row"><Select label="Section" value={section} choices={['All sections',...new Set([...data.candidates,...extra].map(item => item.section))]} change={setSection} />
        <button className="button secondary small" onClick={() => setWide(!wide)}>{wide ? 'Grid layout' : 'Full-width layout'}</button></div>
        <div className="button-row">{saved.data?.map(s => <button className="text-link" key={s.id} onClick={() => {setSection('All sections');reopen(s.id)}}>Open {s.title} · v{s.version}</button>)}</div></>}
      {error && <p role="alert">{error}</p>}
      <div className={'chart-gallery grid gap-4 '+ (wide ? '' : 'xl:grid-cols-2')}>{[...(compact ? data.candidates.slice(0,4) : data.candidates), ...extra].map((item,i) => (section === 'All sections' || item.section === section) &&
        <Card key={data.version+'-'+i} item={item} version={item.version || data.version} fields={data.fields} id={id} refresh={saved.reload}
          copy={!compact && (next => setExtra(list => [...list,next]))} />)}</div></>}</ResourceState>
  </Panel>
}
