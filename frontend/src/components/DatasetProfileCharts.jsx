import ChartRenderer from './ChartRenderer'
import { Panel } from './UI'
import { number } from '../utils/format'

const plottedLabel = (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')

function profileBar(items, { color, axisTitle, suffix = '', maximum }) {
  const positions = items.map((_, index) => index)
  return {
    data: [{
      type: 'bar',
      orientation: 'h',
      x: items.map((item) => item.value),
      y: positions,
      customdata: items.map((item) => plottedLabel(item.label)),
      marker: { color },
      hovertemplate: '%{customdata}<br>%{x:.4~g}' + suffix + '<extra></extra>',
    }],
    layout: {
      margin: { l: 130, r: 20, t: 12, b: 48 },
      xaxis: {
        title: { text: axisTitle }, rangemode: 'tozero', ticksuffix: suffix,
        ...(maximum === undefined
          ? { dtick: Math.max(1, Math.ceil(Math.max(...items.map((item) => item.value)) / 5)) }
          : { range: [0, maximum] }),
      },
      yaxis: {
        tickmode: 'array', tickvals: positions, autorange: 'reversed',
        ticktext: items.map(({ label }) => plottedLabel(label.length > 19 ? label.slice(0, 18) + '…' : label)),
      },
    },
  }
}

export default function DatasetProfileCharts({ profile, version }) {
  const { columns, row_count: rows, column_count: width, missing_value_count: missing } = profile
  const filled = rows * width - missing
  const completeness = {
    data: [{
      type: 'pie', labels: ['Filled', 'Missing'], values: [filled, missing], hole: 0.58,
      marker: { colors: ['#0f766e', '#f97316'] }, sort: false,
      textinfo: 'percent', textposition: 'inside',
      hovertemplate: '%{label}<br>%{value:,d} cells (%{percent})<extra></extra>',
    }],
    layout: { margin: { l: 12, r: 12, t: 10, b: 10 }, showlegend: true, legend: { orientation: 'h' } },
  }
  const countsByType = new Map()
  for (const column of columns) {
    const type = column.data_type
    countsByType.set(type, (countsByType.get(type) || 0) + 1)
  }
  const sortedTypes = [...countsByType].sort(([left, countLeft], [right, countRight]) => countRight - countLeft || left.localeCompare(right))
  const types = sortedTypes.slice(0, 8).map(([label, value]) => ({ label, value }))
  if (sortedTypes.length > 8) {
    types.push({ label: 'Other types', value: sortedTypes.slice(8).reduce((total, [, count]) => total + count, 0) })
  }
  const incomplete = columns.filter((column) => column.missing_count > 0)
    .sort((left, right) => right.missing_count - left.missing_count)
  const highestMissing = incomplete.slice(0, 10).map((column) => ({
    label: column.column_name, value: column.missing_percentage,
  }))

  return <Panel title="Dataset profile charts" description={'Computed from dataset version ' + version + '.'}>
    <div className="profile-chart-grid">
      <section className="profile-chart" aria-label="Cell completeness chart">
        <h3>Cell completeness</h3>
        <p>{number(filled)} filled · {number(missing)} missing</p>
        <ChartRenderer chart={completeness} execution={'profile-v' + version + '-completeness'} />
      </section>
      <section className="profile-chart" aria-label="Column data types chart">
        <h3>Column data types</h3>
        <p>Number of columns with each detected type.</p>
        <ChartRenderer chart={profileBar(types, { color: '#4f46e5', axisTitle: 'Columns' })}
          execution={'profile-v' + version + '-types'} />
      </section>
      <section className="profile-chart profile-chart-wide" aria-label="Missing values chart">
        <h3>Missing values by column</h3>
        {highestMissing.length ? <>
          <p>{incomplete.length > 10 ? 'Showing the 10 columns with the highest missing rates.' : 'Share of rows missing a value in each affected column.'}</p>
          <ChartRenderer chart={profileBar(highestMissing, { color: '#ea580c', axisTitle: 'Missing rows', suffix: '%', maximum: 100 })}
            execution={'profile-v' + version + '-missing'} />
        </> : <p>All columns are complete in this version.</p>}
      </section>
    </div>
  </Panel>
}
