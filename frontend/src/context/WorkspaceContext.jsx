import { useEffect, useState } from 'react'
import { getDatasets, getHealth } from '../services/api'
import useResource from '../hooks/useResource'
import { Workspace } from './workspace'
import { useSession } from './session'

const DEFAULTS = { theme: 'light', name: 'Analyst', useAI: true }

function preferences(key) {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(key) || '{}') }
  } catch {
    return DEFAULTS
  }
}

export function WorkspaceProvider({ children }) {
  const { account } = useSession()
  const key = 'insightforge.preferences.' + account.id
  const [settings, setSettings] = useState(() => preferences(key))
  const datasets = useResource(getDatasets)
  const health = useResource(getHealth)

  useEffect(() => {
    const system = window.matchMedia('(prefers-color-scheme: dark)')
    function apply() {
      document.documentElement.dataset.theme = settings.theme === 'system' ? (system.matches ? 'dark' : 'light') : settings.theme
    }
    apply()
    system.addEventListener('change', apply)
    try {
      localStorage.setItem(key, JSON.stringify(settings))
    } catch {
      // Preferences still work for the current session when local storage is disabled.
    }
    return () => system.removeEventListener('change', apply)
  }, [key, settings])

  const updateSettings = (update) => setSettings((current) => ({ ...current, ...update }))
  return <Workspace.Provider value={{ datasets, health, settings, updateSettings }}>{children}</Workspace.Provider>
}
