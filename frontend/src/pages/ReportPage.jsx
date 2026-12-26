import { useCallback } from 'react'
import { ArrowLeft, Download, MessageSquareText, Printer } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import AnalysisResult from '../components/AnalysisResult'
import { Heading, Panel, ResourceState } from '../components/UI'
import useResource from '../hooks/useResource'
import { getAnalysis, getDataset, getHistory } from '../services/api'
import { analysisLink } from '../utils/format'

function download(filename, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function csvField(value) {
  if (value == null) return '""'
  let text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  if (typeof value === 'string' && /^[\s]*[=+@-]|^[\t\r\n]/.test(text)) text = "'" + text
  return '"' + text.replaceAll('"', '""') + '"'
}

function resultCsv(rows) {
  const headers = [...new Set(rows.flatMap((row) => Object.keys(row)))]
  return [headers.map(csvField).join(','), ...rows.map((row) => headers.map((key) => csvField(row[key])).join(','))].join('\r\n')
}

export default function ReportPage() {
  const { id, execution } = useParams()
  const report = useResource(useCallback(async (signal) => {
    const [result, dataset] = await Promise.all([getAnalysis(id, execution, signal), getDataset(id, signal)])
    const history = result.conversation_id
      ? await getHistory({ dataset_id: id, conversation_id: result.conversation_id, limit: 50 }, signal).catch(() => [])
      : []
    return { result, dataset, question: history.find((entry) => entry.execution_id === execution)?.question }
  }, [id, execution]))
  return <div className="page-stack report-page">
    <Link to="/reports" className="text-link back-link"><ArrowLeft size={16} /> All reports</Link>
    <ResourceState resource={report}>{({ result, dataset, question }) => <>
      <Heading title={question || 'Analysis report'} description={dataset.name + ' · Dataset version ' + result.dataset_version}>
        <Link className="button secondary" to={analysisLink(id, result.conversation_id)}><MessageSquareText size={17} /> Open conversation</Link>
      </Heading>
      {result.status === 'completed' && <div className="button-row report-actions">
        {result.results.length > 0 && <button className="button secondary" type="button"
          onClick={() => download('analysis-' + execution + '.csv', resultCsv(result.results), 'text/csv;charset=utf-8')}><Download size={16} /> Download CSV</button>}
        <button className="button secondary" type="button" onClick={() => download('analysis-' + execution + '.json', JSON.stringify(result, null, 2), 'application/json')}><Download size={16} /> Download JSON</button>
        <button className="button secondary" type="button" onClick={() => window.print()}><Printer size={16} /> Print</button>
      </div>}
      <Panel className="report-body"><AnalysisResult result={result} report /></Panel>
    </>}</ResourceState>
  </div>
}
