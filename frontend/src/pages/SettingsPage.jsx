import { useState } from 'react'
import { Wifi } from 'lucide-react'
import { Heading, Panel, ResourceState, StatusBadge } from '../components/UI'
import { useWorkspace } from '../context/workspace'
import useResource from '../hooks/useResource'
import { getProvider } from '../services/api'
import { label } from '../utils/format'

export default function SettingsPage() {
  const { settings, updateSettings, health } = useWorkspace()
  const provider = useResource(getProvider)
  const [name, setName] = useState(settings.name)
  const [saved, setSaved] = useState(false)
  return <div className="page-stack settings-page">
    <Heading title="Settings" description="Manage your workspace preferences and check service availability." />
    <Panel title="Profile" description="Your display name is saved in this browser.">
      <form className="settings-form" onSubmit={(event) => { event.preventDefault(); if (name.trim()) { updateSettings({ name: name.trim() }); setSaved(true) } }}>
        <label className="field"><span>Display name</span><input value={name} maxLength={60} onChange={(event) => { setName(event.target.value); setSaved(false) }} required /></label>
        <button className="button primary" type="submit">Save name</button>{saved && <span role="status">Name saved.</span>}
      </form>
    </Panel>
    <Panel title="Appearance">
      <label className="field"><span>Theme</span><select value={settings.theme} onChange={(event) => updateSettings({ theme: event.target.value })}>
        <option value="light">Light</option><option value="dark">Dark</option><option value="system">Match system</option>
      </select></label>
    </Panel>
    <Panel title="Analytics" description="Use the AI provider for questions that need language interpretation.">
      <label className="check-setting"><input type="checkbox" checked={settings.useAI} onChange={(event) => updateSettings({ useAI: event.target.checked })} />
        Allow AI-assisted planning</label>
    </Panel>
    <Panel title="Service status" action={<button className="button secondary small" type="button" onClick={() => { health.reload(); provider.reload() }}><Wifi size={15} /> Refresh</button>}>
      <div className="settings-status"><strong>InsightForge API</strong><ResourceState resource={health}>{(result) => <StatusBadge status={result.status} />}</ResourceState></div>
      <div className="settings-status"><strong>Groq provider</strong><ResourceState resource={provider}>{(result) => <div>
        <StatusBadge status={result.status} />
        {result.message && <p>{result.message}</p>}
        {result.issue && <p>{label(result.issue)}</p>}
      </div>}</ResourceState></div>
    </Panel>
  </div>
}
