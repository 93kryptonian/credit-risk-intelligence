import { Suspense, lazy } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from '@/auth/AuthContext'
import { AppShell } from '@/components/AppShell'
import { LoadingBlock } from '@/components/states'
import { Toaster } from '@/components/ui/sonner'
import { ApiError } from '@/lib/api'
import { ApplicationsPage } from '@/pages/ApplicationsPage'
import { LoginPage } from '@/pages/LoginPage'
import { QueuePage } from '@/pages/QueuePage'

const lazyPage = <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, name: K) => lazy(() => load().then((m) => ({ default: m[name] })))
const AdminPage = lazyPage(() => import('@/pages/AdminPage'), 'AdminPage')
const ApplicationDetailPage = lazyPage(() => import('@/pages/ApplicationDetailPage'), 'ApplicationDetailPage')
const DashboardPage = lazyPage(() => import('@/pages/DashboardPage'), 'DashboardPage')
const ModelsPage = lazyPage(() => import('@/pages/ModelsPage'), 'ModelsPage')
const PortfolioPage = lazyPage(() => import('@/pages/PortfolioPage'), 'PortfolioPage')
const EditApplicationPage = lazyPage(() => import('@/pages/EditApplicationPage'), 'EditApplicationPage')
const NewApplicationPage = lazyPage(() => import('@/pages/NewApplicationPage'), 'NewApplicationPage')

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
    },
  },
})

function RequireAuth({ roles, children }: { roles?: string[]; children: React.ReactNode }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <LoadingBlock className="mx-auto mt-24 max-w-sm" rows={3} />
  if (!user) return <Navigate to="/login" state={{ from: location.pathname + location.search }} replace />
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Suspense fallback={<LoadingBlock className="mx-auto mt-24 max-w-sm" rows={3} />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <RequireAuth>
                  <AppShell />
                </RequireAuth>
              }
            >
              <Route index element={<DashboardPage />} />
              <Route path="queue" element={<QueuePage />} />
              <Route path="applications" element={<ApplicationsPage />} />
              <Route
                path="applications/new"
                element={
                  <RequireAuth roles={['analyst']}>
                    <NewApplicationPage />
                  </RequireAuth>
                }
              />
              <Route path="applications/:id" element={<ApplicationDetailPage />} />
              <Route
                path="applications/:id/edit"
                element={
                  <RequireAuth roles={['analyst']}>
                    <EditApplicationPage />
                  </RequireAuth>
                }
              />
              <Route path="portfolio" element={<PortfolioPage />} />
              <Route path="models" element={<ModelsPage />} />
              <Route
                path="admin"
                element={
                  <RequireAuth roles={['administrator']}>
                    <AdminPage />
                  </RequireAuth>
                }
              />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
          </Suspense>
        </BrowserRouter>
        <Toaster position="top-right" />
      </AuthProvider>
    </QueryClientProvider>
  )
}
