import { useEffect, useState } from 'react'
import factory from 'react-plotly.js/factory'
import plotly from 'plotly.js/dist/plotly.min.js'

const createPlotlyComponent = typeof factory === 'function' ? factory : factory.default
const Plot = createPlotlyComponent(typeof plotly.newPlot === 'function' ? plotly : plotly.default)

function readableTrace(trace, chart) {
  if (trace.type === 'bar' && chart.data.length === 1 && trace.x?.length <= 12 && !trace.texttemplate) {
    const channel = trace.orientation === 'h' ? 'x' : 'y'
    const suffix = chart.layout?.[channel + 'axis']?.ticksuffix === '%' ? '%' : ''
    return { ...trace, texttemplate: '%{' + channel + ':,.6~r}' + suffix, textposition: 'auto' }
  }
  if (trace.type === 'heatmap' && trace.x.length <= 6 && trace.y.length <= 6) {
    return { ...trace, texttemplate: chart.kind === 'correlation_heatmap' ? '%{z:.2f}' : '%{z:,.4~g}' }
  }
  if (trace.type === 'pie' && trace.labels?.length <= 5 && !trace.textinfo) {
    return { ...trace, textinfo: 'label+percent', textposition: 'inside' }
  }
  return trace
}

export default function PlotlyCanvas({ chart, execution }) {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme !== 'light')
  useEffect(() => {
    const update = () => setDark(document.documentElement.dataset.theme !== 'light')
    const observer = new MutationObserver(update)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => observer.disconnect()
  }, [])
  const { width: _width, height: _height, ...layout } = chart.layout || {}
  const grid = dark ? '#354b67' : '#dce5f3'
  const axis = (options) => ({ gridcolor: grid, zerolinecolor: grid, ...options })
  return <Plot
    data={chart.data.map(trace => readableTrace(
      dark && chart.darkMarker ? { ...trace, marker: chart.darkMarker } : trace, chart
    ))}
    layout={{
      ...layout, autosize: true, paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
      uniformtext: { minsize: 11, mode: 'hide' },
      font: { ...layout.font, family: 'DM Sans Variable, system-ui, sans-serif', color: dark ? '#f1f6ff' : '#263652' },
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
