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

export default function ChartRenderer({ chart, execution }) {
  if (!chart?.data?.length) return null
  return <div className="chart-frame"><ChartBoundary key={execution}>
    <Suspense fallback={<LoadingSkeleton rows={4} label="Loading chart" />}>
      <PlotlyCanvas chart={chart} execution={execution} />
    </Suspense>
  </ChartBoundary></div>
}
