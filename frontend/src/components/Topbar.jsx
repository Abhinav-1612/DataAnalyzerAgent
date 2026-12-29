import { Menu, Moon, Sun } from 'lucide-react'
import { useWorkspace } from '../context/workspace'

export default function WorkspaceControls({ openMenu }) {
  const { settings, updateSettings } = useWorkspace()
  const dark = settings.theme === 'dark' || (settings.theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
  return <div className="workspace-controls">
    <button type="button" className="icon-button mobile-only menu-toggle" aria-label="Open navigation" onClick={openMenu}><Menu size={21} /></button>
    <button type="button" className="icon-button theme-toggle" aria-label={dark ? 'Use light theme' : 'Use dark theme'}
      onClick={() => updateSettings({ theme: dark ? 'light' : 'dark' })}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
  </div>
}
