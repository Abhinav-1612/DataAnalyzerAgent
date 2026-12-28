import { useRef } from 'react'
import { ArrowUp, ArrowUpRight, Bot, MessageSquareText } from 'lucide-react'
import AnalysisResult from './AnalysisResult'
import { EmptyState, ErrorState, LoadingSkeleton } from './UI'

const chartOptions = [
  ['auto', 'Automatic'], ['bar', 'Bar chart'], ['horizontal_bar', 'Horizontal bar chart'],
  ['line', 'Line chart'], ['area', 'Area chart'], ['pie', 'Pie chart'], ['donut', 'Donut chart'],
  ['scatter', 'Scatter plot'], ['histogram', 'Histogram'], ['box', 'Box plot'],
  ['heatmap', 'Heatmap'], ['correlation_heatmap', 'Correlation heatmap'], ['table', 'Table only'],
]

export function ChatInput({ question, setQuestion, chart, setChart, submit, disabled }) {
  const form = useRef(null)
  return <form className="chat-form" ref={form} onSubmit={(event) => { event.preventDefault(); if (question.trim()) submit(question) }}>
    <div className="chat-input">
      <textarea aria-label="Ask a question" placeholder="Ask a question about your dataset…" rows={2} maxLength={1000}
        value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault()
            form.current.requestSubmit()
          }
        }} />
      <button type="submit" className="button primary send-button" aria-label="Send question" disabled={disabled || !question.trim()}><ArrowUp size={20} /></button>
    </div>
    <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
      <label className="field-label inline-field"><span>Chart</span>
        <select value={chart} onChange={(event) => setChart(event.target.value)} disabled={disabled}>
          {chartOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <small>A chart named in your question takes priority.</small>
    </div>
  </form>
}

export function ChatMessage({ turn }) {
  return <article className="chat-turn">
    <div className="user-message"><span className="sr-only">Your question</span>{turn.question}</div>
    <div className="assistant-message">
      <span className="assistant-icon" aria-hidden="true"><Bot size={18} /></span>
      <div className="assistant-body">
        {turn.error ? <ErrorState error={turn.error} /> : turn.result && !['queued', 'running'].includes(turn.result.status)
          ? <AnalysisResult result={turn.result} />
          : <p className="chat-progress" role="status">{turn.result?.answer || 'Submitting your question…'}</p>}
      </div>
    </div>
  </article>
}

export default function ChatWindow({ turns, questions, loading, selectSuggestion, children }) {
  return <section className="panel chat-window">
    <div className="chat-messages" aria-label="Conversation">
      {loading && turns.length === 0 && <LoadingSkeleton label="Loading conversation" />}
      {!loading && turns.length === 0 && <>
        <EmptyState icon={MessageSquareText} title="Ask a question about your data"
          description="Explore a trend, compare groups, or summarize a column." />
        <div className="chat-suggestions">{questions.slice(0, 4).map((question) => <button type="button" className="suggestion-link"
          key={question} onClick={() => selectSuggestion(question)}>{question}<ArrowUpRight size={15} /></button>)}</div>
      </>}
      {turns.map((turn) => <ChatMessage key={turn.key} turn={turn} />)}
    </div>
    {children}
  </section>
}
