import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Link, RouterProvider } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '@fontsource-variable/bricolage-grotesque'
import './i18n'
import { useTranslation } from 'react-i18next'
import './styles.css'
import { isTimeout, isUnauthorized } from './api'
import { Layout } from './components'
import { LivePage } from './pages/Live'
import { HistoryPage } from './pages/History'
import { SettingsPage } from './pages/Settings'

function NotFound() {
  const { t } = useTranslation()
  return <p className='notice'>{t('app.notFound')} <Link to='/'>{t('app.goLive')}</Link></p>
}

const router = createBrowserRouter([
  {
    path: '/',
    element: <Layout />,
    children: [
      { index: true, element: <LivePage /> },
      { path: 'history', element: <HistoryPage /> },
      { path: 'history/:date', element: <HistoryPage /> },
      { path: 'settings', element: <SettingsPage /> },
      { path: '*', element: <NotFound /> },
    ],
  },
])

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // a timeout already waited 5 s: show the error instead of waiting another 5
      retry: (failures, e) => failures < 1 && !isUnauthorized(e) && !isTimeout(e),
      staleTime: 5000,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
