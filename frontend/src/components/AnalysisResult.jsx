import { ArrowUpRight, CheckCircle2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import ChartRenderer from './ChartRenderer'
import ResultTable from './ResultTable'
import { StatusBadge } from './UI'

export default function AnalysisResult({ result, report = false }) {
  const titles = { column_list: 'Dataset columns', numeric_summary: 'Numerical summary' }
  const resultsTitle = titles[result.result_kind] || 'Numerical results'
  const chart = result.chart?.kind === 'indicator' ? null : result.chart
  const compact = !chart && result.plan?.operation === 'aggregate' && !result.plan.group_by?.length && result.results?.length === 1
  const sections = [
    ['Important findings', result.insights],
    ['Assumptions', result.assumptions],
    ['Data limitations', result.limitations?.filter((item) => item !== result.chart_note)],
  ].filter(([, items]) => items?.length)
  return <div className="analysis-result">
    <div className="result-head">
      {result.validation && result.status !== 'needs_clarification' && <span className="validation-tag"><CheckCircle2 size={15} /> Validation <StatusBadge status={result.validation.passed ? 'passed' : 'failed'} /></span>}
      {result.status !== 'completed' && <StatusBadge status={result.status} />}
      {!report && result.status === 'completed' && <Link className="text-link" to={'/reports/' + result.dataset_id + '/' + result.execution_id}>Open report <ArrowUpRight size={15} /></Link>}
    </div>
    <p className="result-answer">{result.answer}</p>
    {result.metric_definition && <div className="metric-definition"><strong>Metric definition</strong><p>{result.metric_definition}</p></div>}
    <ChartRenderer chart={chart} execution={result.execution_id} />
    {result.chart_note && <p className="muted">{result.chart_note}</p>}
    {result.results?.length > 0 && <details className="result-details" open={!compact}><summary>{resultsTitle}</summary><ResultTable rows={result.results} caption={resultsTitle} /></details>}
    {sections.map(([title, items]) => <details className="result-details" key={title}><summary>{title}</summary>
      <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </details>)}
  </div>
}
