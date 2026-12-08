import { Navigate, Outlet } from 'react-router'
import { useAuth } from './AuthProvider'

/** Agent pages need a target: in central mode, pick a node first. */
export function NodeRequired() {
  const { session, node } = useAuth()
  if (session?.mode === 'central' && !node) return <Navigate to="/nodes" replace />
  return <Outlet />
}
