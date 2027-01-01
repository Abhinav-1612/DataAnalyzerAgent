import { Suspense, lazy } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { LoadingSkeleton } from './components/UI'
import { WorkspaceProvider } from './context/WorkspaceContext'
import SessionProvider, { RequireAccount } from './context/SessionProvider'
import AuthPage from './pages/AuthPage'
import LandingPage from './pages/LandingPage'
import AppLayout from './layouts/AppLayout'
import DashboardPage from './pages/DashboardPage'
import DatasetPage from './pages/DatasetPage'
import DatasetsPage from './pages/DatasetsPage'
import HistoryPage from './pages/HistoryPage'
import NotFoundPage from './pages/NotFoundPage'
import SettingsPage from './pages/SettingsPage'

const AnalysisPage = lazy(() => import('./pages/AnalysisPage'))
const ReportPage = lazy(() => import('./pages/ReportPage'))

function App() {
  return (
    <BrowserRouter><SessionProvider><Suspense fallback={<LoadingSkeleton label="Loading workspace" />}>
      <Routes>
        <Route path="welcome" element={<LandingPage />} />
        <Route path="login" element={<AuthPage key="login" />} />
        <Route path="register" element={<AuthPage registration key="register" />} />
        <Route element={<RequireAccount />}>
          <Route element={<WorkspaceProvider><AppLayout /></WorkspaceProvider>}>
          <Route index element={<DashboardPage />} />
          <Route path="dashboard" element={<Navigate to="/" replace />} />
          <Route path="datasets" element={<DatasetsPage />} />
          <Route path="datasets/:id/:tab?" element={<DatasetPage />} />
          <Route path="analysis" element={<AnalysisPage />} />
          <Route path="history" element={<HistoryPage />} />
          <Route path="reports" element={<HistoryPage reports />} />
          <Route path="reports/:id/:execution" element={<ReportPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </Suspense></SessionProvider></BrowserRouter>
  )
}

export default App
