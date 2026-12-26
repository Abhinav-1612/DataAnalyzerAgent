import { useEffect, useState } from 'react'
import { getDatasets, getHealth } from '../services/api'
import useResource from '../hooks/useResource'
import { Workspace } from './workspace'

const DEFAULTS = { theme: 'light', name: 'Analyst', useAI: true }

function preferences() {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem('insightforge.preferences') || '{}') }
  } catch {
    return DEFAULTS
  }
}

export function WorkspaceProvider({ children }) {
  const [settings, setSettings] = useState(preferences)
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
      localStorage.setItem('insightforge.preferences', JSON.stringify(settings))
    } catch {
      // Preferences still work for the current session when local storage is disabled.
    }
    return () => system.removeEventListener('change', apply)
  }, [settings])

  const updateSettings = (update) => setSettings((current) => ({ ...current, ...update }))
  return <Workspace.Provider value={{ datasets, health, settings, updateSettings }}>{children}</Workspace.Provider>
}
