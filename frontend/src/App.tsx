import { lazy, Suspense, useEffect, useState } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import { ErrorBoundary } from './components/ErrorBoundary'
import { Spinner } from './components/legacy'
import { OfflineBanner } from './components/OfflineBanner'
import { useAuth } from './context'

const Landing = lazy(() => import('./pages/Landing'))
const Login = lazy(() => import('./pages/Login'))
const Analyst = lazy(() => import('./pages/Analyst'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Incidents = lazy(() => import('./pages/Incidents'))
const Predictions = lazy(() => import('./pages/Predictions'))
const Automation = lazy(() => import('./pages/Automation'))
const AutomationWorkflow = lazy(() => import('./pages/Automation').then((m) => ({ default: m.AutomationWorkflow })))
const Workflows = lazy(() => import('./pages/Workflows'))
const WorkflowsDetail = lazy(() => import('./pages/WorkflowsDetail'))
const Customers = lazy(() => import('./pages/Customers'))
const AuditPage = lazy(() => import('./pages/AuditPage'))
const WhatIf = lazy(() => import('./pages/WhatIf'))
const Risks = lazy(() => import('./pages/Risks'))
const Approvals = lazy(() => import('./pages/Approvals'))
const Impact = lazy(() => import('./pages/Impact'))
const Health = lazy(() => import('./pages/Health'))
const Models = lazy(() => import('./pages/Models'))
const Data = lazy(() => import('./pages/Data'))
const Knowledge = lazy(() => import('./pages/Knowledge'))
const Reports = lazy(() => import('./pages/Reports'))
const Security = lazy(() => import('./pages/Security'))
const Users = lazy(() => import('./pages/Users'))
const Settings = lazy(() => import('./pages/Settings'))
const DemoChooser = lazy(() => import('./pages/Demo').then((m) => ({ default: m.DemoChooser })))
const DemoRoute = lazy(() => import('./pages/Demo').then((m) => ({ default: m.DemoRoute })))

function Protected({ shell }: { shell?: boolean }) {
  const { user, guest } = useAuth()
  const loc = useLocation()
  // Visitors without an account get a read-only guest (viewer) session instead of a sign-in wall.
  const [guestFailed, setGuestFailed] = useState(false)
  useEffect(() => { if (!user && !guestFailed) guest().catch(() => setGuestFailed(true)) }, [user, guest, guestFailed])
  if (!user && guestFailed) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />
  if (!user) return <div className="grid min-h-screen place-items-center text-slate-400"><Spinner className="h-6 w-6" /></div>
  return shell ? <AppShell /> : <><OfflineBanner /><Outlet /></>
}

const Fallback = () => <div className="grid min-h-[40vh] place-items-center text-slate-400"><Spinner className="h-6 w-6" /></div>

export default function App() {
  return (
    <BrowserRouter>
      <ErrorBoundary scope="page" name="app">
        <Suspense fallback={<div className="grid min-h-screen place-items-center text-slate-400"><Spinner className="h-6 w-6" /></div>}>
          <Routes>
            <Route path="/" element={<Landing />} />
            <Route path="/login" element={<Login />} />
            <Route path="/workflows" element={<Workflows />} />
            <Route path="/workflows/:id" element={<WorkflowsDetail />} />
            <Route element={<Protected />}>
              <Route path="/demo" element={<DemoChooser />} />
              <Route path="/demo/:id" element={<DemoRoute />} />
            </Route>
            <Route path="/app" element={<Protected shell />}>
              <Route index element={<Suspense fallback={<Fallback />}><Dashboard /></Suspense>} />
              <Route path="analyst" element={<Suspense fallback={<Fallback />}><Analyst /></Suspense>} />
              <Route path="predictive" element={<Suspense fallback={<Fallback />}><Predictions /></Suspense>} />
              <Route path="customers" element={<Suspense fallback={<Fallback />}><Customers /></Suspense>} />
              <Route path="incidents" element={<Suspense fallback={<Fallback />}><Incidents /></Suspense>} />
              <Route path="automation" element={<Suspense fallback={<Fallback />}><Automation /></Suspense>} />
              <Route path="automation/:id" element={<Suspense fallback={<Fallback />}><AutomationWorkflow /></Suspense>} />
              <Route path="audit" element={<Suspense fallback={<Fallback />}><AuditPage /></Suspense>} />
              <Route path="whatif" element={<Suspense fallback={<Fallback />}><WhatIf /></Suspense>} />
              <Route path="risks" element={<Suspense fallback={<Fallback />}><Risks /></Suspense>} />
              <Route path="approvals" element={<Suspense fallback={<Fallback />}><Approvals /></Suspense>} />
              <Route path="impact" element={<Suspense fallback={<Fallback />}><Impact /></Suspense>} />
              <Route path="health" element={<Suspense fallback={<Fallback />}><Health /></Suspense>} />
              <Route path="models" element={<Suspense fallback={<Fallback />}><Models /></Suspense>} />
              <Route path="data" element={<Suspense fallback={<Fallback />}><Data /></Suspense>} />
              <Route path="knowledge" element={<Suspense fallback={<Fallback />}><Knowledge /></Suspense>} />
              <Route path="reports" element={<Suspense fallback={<Fallback />}><Reports /></Suspense>} />
              <Route path="security" element={<Suspense fallback={<Fallback />}><Security /></Suspense>} />
              <Route path="users" element={<Suspense fallback={<Fallback />}><Users /></Suspense>} />
              <Route path="settings" element={<Suspense fallback={<Fallback />}><Settings /></Suspense>} />
              <Route path="*" element={<Navigate to="/app" replace />} />
            </Route>
            {/* v1 URLs */}
            <Route path="/analyst" element={<Navigate to="/app/analyst" replace />} />
            <Route path="/dashboard" element={<Navigate to="/app" replace />} />
            <Route path="/anomalies" element={<Navigate to="/app/incidents" replace />} />
            <Route path="/predictions" element={<Navigate to="/app/predictive" replace />} />
            <Route path="/automation" element={<Navigate to="/app/automation" replace />} />
            <Route path="/customers" element={<Navigate to="/app/customers" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </BrowserRouter>
  )
}
