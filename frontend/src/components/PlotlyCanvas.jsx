import { useEffect, useState } from 'react'
import factory from 'react-plotly.js/factory'
import plotly from 'plotly.js/dist/plotly.min.js'

const createPlotlyComponent = typeof factory === 'function' ? factory : factory.default
const Plot = createPlotlyComponent(typeof plotly.newPlot === 'function' ? plotly : plotly.default)

export default function PlotlyCanvas({ chart, execution }) {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme !== 'light')
  useEffect(() => {
    const update = () => setDark(document.documentElement.dataset.theme !== 'light')
    const observer = new MutationObserver(update)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => observer.disconnect()
  }, [])
  const { width: _width, height: _height, ...layout } = chart.layout || {}
  const grid = dark ? '#393125' : '#dce5f3'
  const axis = (options) => ({ gridcolor: grid, zerolinecolor: grid, ...options })
  return <Plot
    data={chart.data}
    layout={{
      ...layout, autosize: true, paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
      font: { ...layout.font, family: 'Inter, system-ui, sans-serif', color: dark ? '#f6f1e6' : '#263652' },
      xaxis: axis(layout.xaxis), yaxis: axis(layout.yaxis), uirevision: execution,
    }}
    config={{
      ...chart.config, responsive: true, displaylogo: false,
      toImageButtonOptions: { format: 'png', filename: 'insightforge-' + (execution || 'chart') },
    }}
    useResizeHandler
    style={{ width: '100%', height: '100%' }}
  />
}
