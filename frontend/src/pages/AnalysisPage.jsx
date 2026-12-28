import { useCallback, useEffect, useRef, useState } from 'react'
import { Database, MessageSquarePlus } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import AgentActivityPanel from '../components/AgentActivityPanel'
import ChatWindow, { ChatInput } from '../components/ChatWindow'
import { EmptyState, ErrorState, Heading, Panel, ResourceState } from '../components/UI'
import { useWorkspace } from '../context/workspace'
import useResource from '../hooks/useResource'
import { getAnalysis, getHistory, getQuestions, getTrace, isCancelled, resumeAnalysis, startAnalysis } from '../services/api'

const pending = (result) => ['running', 'queued'].includes(result?.status)

function pause(signal) {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve()
    const timer = setTimeout(finish, 650)
    function finish() {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
    signal.addEventListener('abort', finish, { once: true })
  })
}

export default function AnalysisPage() {
  const { datasets } = useWorkspace()
  const [search, setSearch] = useSearchParams()
  const [reset, setReset] = useState(0)
  return <div className="page-stack">
    <Heading title="New analysis" description="Ask questions and explore verified results from your datasets." />
    <ResourceState resource={datasets}>{(items) => {
      const selected = items.find((item) => item.dataset_id === search.get('dataset')) || items[0]
      if (!selected) return <Panel><EmptyState icon={Database} title="Upload a dataset to start an analysis"
        description="Select a CSV or Excel file and then ask a question about its contents."><Link className="button primary" to="/datasets">Go to datasets</Link></EmptyState></Panel>
      const id = selected.dataset_id
      const conversation = selected.dataset_id === search.get('dataset') ? /^\d+$/.test(search.get('conversation') || '') && Number(search.get('conversation')) || null : null
      return <>
        <div className="analysis-toolbar">
          <label className="field inline-field"><Database size={17} /><span>Dataset</span>
            <select value={id} onChange={(event) => setSearch({ dataset: event.target.value })}>
              {items.map((item) => <option key={item.dataset_id} value={item.dataset_id}>{item.name}</option>)}
            </select>
          </label>
          <button className="button secondary" type="button" onClick={() => { setSearch({ dataset: id }); setReset((value) => value + 1) }}>
            <MessageSquarePlus size={16} /> New conversation
          </button>
        </div>
        <Conversation key={id + ':' + reset} id={id} conversation={conversation} prompt={search.get('prompt') || ''}
          saveConversation={(value) => setSearch({ dataset: id, conversation: String(value) }, { replace: true })} />
      </>
    }}</ResourceState>
  </div>
}

function Conversation({ id, conversation, prompt, saveConversation }) {
  const { settings } = useWorkspace()
  const [draft, setDraft] = useState(null)
  const [chart, setChart] = useState('auto')
  const question = draft?.prompt === prompt ? draft.text : prompt
  const setQuestion = (text) => setDraft({ prompt, text })
  const [localTurns, setLocalTurns] = useState([])
  const [traceState, setTraceState] = useState({})
  const [busy, setBusy] = useState(false)
  const [networkError, setNetworkError] = useState(null)
  const active = useRef(null)
  const lastExecution = useRef(null)
  const liveConversation = useRef(null)
  const turnNumber = useRef(0)
  useEffect(() => () => active.current?.abort(), [])
  const suggestions = useResource(useCallback(async (signal) => (
    await getQuestions(id, signal)
  ).suggested_questions.map((item) => item.question), [id]))
  const saved = useResource(useCallback(async (signal) => {
    if (!conversation) return null
    const entries = await getHistory({ dataset_id: id, conversation_id: conversation, limit: 30 }, signal)
    const turns = await Promise.all(entries.reverse().map(async (entry) => {
      const turn = { key: entry.execution_id, question: entry.question }
      try {
        return { ...turn, result: await getAnalysis(id, entry.execution_id, signal) }
      } catch (error) {
        return { ...turn, error }
      }
    }))
    const execution = turns.at(-1)?.key
    const activity = execution ? await getTrace(id, execution, signal).catch(() => null) : null
    return { turns, activity }
  }, [id, conversation]))

  const restored = saved.data
  const local = localTurns.filter((turn) => !conversation || !turn.conversation || turn.conversation === conversation)
  const localIds = new Set(local.map((turn) => turn.result?.execution_id))
  const turns = [...(restored?.turns || []).filter((turn) => !localIds.has(turn.key)), ...local]
  const trace = traceState.data || restored?.activity
  const resumable = [...turns].reverse().find((turn) => pending(turn.result))

  function updateTurn(key, update) {
    setLocalTurns((previous) => {
      const exists = previous.some((turn) => turn.key === key)
      if (!exists) return [...previous, { key, ...update }]
      return previous.map((turn) => turn.key === key ? { ...turn, ...update } : turn)
    })
  }

  async function collect(execution, turn, signal) {
    const deadline = Date.now() + 120000
    while (!signal.aborted) {
      const [result, activity] = await Promise.allSettled([getAnalysis(id, execution, signal), getTrace(id, execution, signal)])
      if (signal.aborted) return
      if (activity.status === 'fulfilled') setTraceState({ data: activity.value })
      else setTraceState((previous) => ({ ...previous, error: true }))
      if (result.status === 'rejected') throw result.reason
      updateTurn(turn.key, { ...turn, result: result.value })
      if (!pending(result.value)) {
        try {
          const finalTrace = await getTrace(id, execution, signal)
          if (!signal.aborted) setTraceState({ data: finalTrace })
        } catch (error) {
          if (!isCancelled(error)) setTraceState((previous) => ({ ...previous, error: true }))
        }
        return
      }
      if (Date.now() >= deadline) throw new Error('The analysis is still running. Check the saved run to continue.')
      await pause(signal)
    }
  }

  async function run(text, existing) {
    if (active.current || (!existing && !text?.trim())) return
    const controller = new AbortController()
    active.current = controller
    const { signal } = controller
    const selectedConversation = conversation || liveConversation.current
    let turn = existing || { key: 'local-' + ++turnNumber.current, question: text.trim(), conversation: selectedConversation }
    lastExecution.current = existing?.result?.execution_id || null
    setNetworkError(null)
    setTraceState({})
    setBusy(true)
    if (!existing) {
      setQuestion('')
      updateTurn(turn.key, turn)
    }
    try {
      const result = existing
        ? await resumeAnalysis(id, lastExecution.current, signal)
        : await startAnalysis(id, {
          question: turn.question, conversation_id: selectedConversation, use_ai: settings.useAI,
          visualization: chart === 'auto' ? null : chart, background: true,
        }, signal)
      lastExecution.current = result.execution_id
      if (!existing) setChart('auto')
      turn = { ...turn, conversation: result.conversation_id }
      updateTurn(turn.key, { ...turn, result })
      if (result.conversation_id && result.conversation_id !== conversation) {
        liveConversation.current = result.conversation_id
        saveConversation(result.conversation_id)
      }
      await collect(result.execution_id, turn, signal)
    } catch (error) {
      if (!isCancelled(error) && !signal.aborted) {
        setNetworkError(error)
        if (!lastExecution.current) {
          setLocalTurns((previous) => previous.filter((item) => item.key !== turn.key))
          setQuestion(turn.question)
        }
      }
    } finally {
      if (active.current === controller) active.current = null
      if (!signal.aborted) setBusy(false)
    }
  }

  return <div className="chat-layout">
    <ChatWindow turns={turns} questions={suggestions.data || []} loading={Boolean(conversation && saved.loading && !local.length)}
      selectSuggestion={setQuestion}>
      {saved.error && <ErrorState error={saved.error} retry={saved.reload} />}
      {networkError && <ErrorState error={networkError} />}
      {!busy && resumable && <button className="button secondary small chat-resume" type="button" onClick={() => run(null, resumable)}>Check saved run</button>}
      <ChatInput question={question} setQuestion={setQuestion} chart={chart} setChart={setChart}
        submit={run} disabled={busy || Boolean(resumable)} />
    </ChatWindow>
    <AgentActivityPanel trace={trace} error={traceState.error} />
  </div>
}
