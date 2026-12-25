import { Outlet } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import Topbar from '../components/Topbar'

function AppLayout() {
  return (
    <div className="min-h-screen bg-[#f7f8fa] text-slate-900 lg:flex">
      <Sidebar />
      <div className="min-w-0 flex-1">
        <Topbar />
        <main className="mx-auto w-full max-w-[1440px] px-5 py-7 sm:px-8 lg:px-10"><Outlet /></main>
      </div>
    </div>
  )
}

export default AppLayout
