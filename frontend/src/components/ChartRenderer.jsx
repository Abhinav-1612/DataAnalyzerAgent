import { Component, lazy, Suspense } from 'react'
import { ErrorState, LoadingSkeleton } from './UI'

const PlotlyCanvas = lazy(() => import('./PlotlyCanvas'))

class ChartBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed
      ? <ErrorState error="The chart could not be rendered. The numerical results are available below." />
      : this.props.children
  }
}

const guides = {
  histogram: 'Each bar counts records in one range. Taller bars show where more values fall.',
  box: 'The middle line marks the median. The box spans the middle 50% of values.',
  scatter: 'Each dot pairs two values. Read across for the horizontal value and up for the vertical value.',
  correlation_heatmap: 'Values near +1 move together and values near −1 move in opposite directions. Near zero means little linear association. Ignore the diagonal.',
  heatmap: 'Read across a row and down a column to compare their intersection. Blank cells have no result.',
  percent_stacked_bar: 'Each bar represents 100% of a group. Compare the same color across bars to see how its share changes.',
  grouped_bar: 'Compare colors within a group, or follow the same color across groups.',
  stacked_bar: 'Each color contributes to the total bar height.',
  time_series: 'Read left to right. Points represent observed periods, and missing periods may be skipped.',
  ecdf: 'At each value, the height shows the fraction of observations at or below it.',
  density: 'Peaks show where values are concentrated. The height is a density, not a record count.',
  violin: 'Wider sections show where more values are concentrated.',
  bubble: 'The position compares two measures. The size of the bubble represents a third.',
  pairwise: 'Each panel compares two measures. Follow their row and column labels to identify the pair.',
}

export default function ChartRenderer({ chart, execution }) {
  if (!chart?.data?.length) return null
  const guide = chart.kind === 'scatter' && chart.layout?.xaxis?.title?.text === 'Dataset row index'
    ? 'Each dot marks a potentially unusual value. Its horizontal position identifies the record. Check the record before removing it.'
    : guides[chart.kind]
  return <><div className="chart-frame"><ChartBoundary key={execution}>
    <Suspense fallback={<LoadingSkeleton rows={4} label="Loading chart" />}>
      <PlotlyCanvas chart={chart} execution={execution} />
    </Suspense>
  </ChartBoundary></div>
  {guide && <p className="chart-guide"><strong>How to read it</strong> {guide}</p>}</>
}
