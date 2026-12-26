import { Activity, ChevronDown } from 'lucide-react'
import { label } from '../utils/format'
import { StatusBadge } from './UI'

const AGENT_LABELS = {
  supervisor: 'Supervisor',
  query_planning: 'Query Planner',
  data_execution: 'Data Executor',
  visualization: 'Visualization Agent',
  critic: 'Critic Agent',
}

export default function AgentActivityPanel({ trace, error }) {
  return <details className="panel trace-panel" open>
    <summary><span className="trace-title"><Activity size={19} /> Agent activity</span><ChevronDown size={17} /></summary>
    {error && <p className="trace-note" role="status">Agent activity is temporarily unavailable.</p>}
    {!error && !trace?.agents?.length && <p className="trace-note">Agent tasks appear here as the backend records them.</p>}
    {trace?.agents?.length > 0 && <ol className="trace-list">
      {trace.agents.map((event, index) => <li key={event.agent + event.task + index}>
        <div><strong>{AGENT_LABELS[event.agent] || label(event.agent)}</strong>
          <small>{label(event.task)}{event.retry_count > 0 ? ' · Retry ' + event.retry_count : ''}</small></div>
        <StatusBadge status={event.status} />
        {event.error && <p>{event.error}</p>}
      </li>)}
    </ol>}
  </details>
}
