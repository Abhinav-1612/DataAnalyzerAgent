import { useState } from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import WorkspaceControls from '../components/Topbar'

export default function AppLayout() {
  const [menu, setMenu] = useState(false)
  return <div className="app-shell" onKeyDown={(event) => { if (event.key === 'Escape') setMenu(false) }}>
    <a className="skip-link" href="#workspace">Skip to content</a>
    {menu && <button type="button" className="nav-overlay" aria-label="Close navigation" onClick={() => setMenu(false)} />}
    <Sidebar open={menu} close={() => setMenu(false)} />
    <div className="app-body">
      <WorkspaceControls openMenu={() => setMenu(true)} />
      <main id="workspace" className="workspace"><Outlet /></main>
    </div>
  </div>
}
