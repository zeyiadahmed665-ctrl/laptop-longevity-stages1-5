import { useState } from 'react'
import Sidebar from './components/Sidebar.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Placeholder from './pages/Placeholder.jsx'
import FullScan from './pages/FullScan.jsx'
import HealthReport from './pages/HealthReport.jsx'
import ByteAssistant from './pages/ByteAssistant.jsx'
import { LangProvider } from './i18n.jsx'

// Simple page switching with useState. No router library needed,
// which keeps the code easy to explain in the viva.
export default function App() {
  const [page, setPage] = useState('dashboard')

  return (
    <LangProvider>
    <div className="app-bg flex gap-4 p-4">
      <Sidebar page={page} onSelect={setPage} />
      <main className="card flex min-h-[calc(100vh-2rem)] flex-1 flex-col justify-center p-8">
        {page === 'dashboard' && <Dashboard onSelect={setPage} />}
        {page === 'scan' && <FullScan />}
        {page === 'report' && <HealthReport />}
        {page === 'byte' && <ByteAssistant />}
        {page === 'settings' && <Placeholder title="Settings" stage="a later stage" />}
        {page === 'about' && <Placeholder title="About" stage="a later stage" />}
      </main>
    </div>
    </LangProvider>
  )
}
