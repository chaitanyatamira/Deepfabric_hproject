import { Link, Navigate, Route, Routes } from 'react-router-dom'
import { useAppSelector } from './app/hooks'
import { Layout } from './components/Layout'
import { LoginPage } from './features/auth/LoginPage'
import { AiInteractionPage, AiPage } from './pages/AiPage'
import { AuditPage } from './pages/AuditPage'
import { ExceptionsPage } from './pages/ExceptionsPage'
import { LocationDetailPage, LocationsPage } from './pages/LocationsPage'
import { NewOrderPage } from './pages/NewOrderPage'
import { OrderDetailPage } from './pages/OrderDetailPage'
import { OrdersPage } from './pages/OrdersPage'
import { SkuDetailPage, SkusPage } from './pages/SkusPage'
import { SupplyPage } from './pages/SupplyPage'

export function App() {
  const token = useAppSelector((s) => s.auth.token)
  if (!token) return <LoginPage />
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/orders" replace />} />
        <Route path="orders" element={<OrdersPage />} />
        <Route path="orders/new" element={<NewOrderPage />} />
        <Route path="orders/:id" element={<OrderDetailPage />} />
        <Route path="exceptions" element={<ExceptionsPage />} />
        <Route path="supply" element={<SupplyPage />} />
        <Route path="skus" element={<SkusPage />} />
        <Route path="skus/:id" element={<SkuDetailPage />} />
        <Route path="locations/:id" element={<LocationDetailPage />} />
        <Route path="locations" element={<LocationsPage />} />
        <Route path="audit" element={<AuditPage />} />
        <Route path="ai" element={<AiPage />} />
        <Route path="ai/interactions/:id" element={<AiInteractionPage />} />
        <Route
          path="*"
          element={
            <div className="empty">
              <h1 className="sr-only">Page not found</h1>
              <p>This page does not exist.</p>
              <Link className="btn btn-sm" to="/orders">
                Go to orders
              </Link>
            </div>
          }
        />
      </Route>
    </Routes>
  )
}
