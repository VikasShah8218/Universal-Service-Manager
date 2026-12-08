import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { createApi, type Api } from '@/api'
import { centralLogin, centralService, type CentralApi } from '@/api/central'
import { createHttpClient, pathId } from '@/api/http'
import { createLazyDemoTransport } from '@/demo/lazyTransport'
import { queryClient } from '@/app/queryClient'
import type { Session } from '@/types/session'
import { readNode, readSession, storeNode, storeSession } from './sessionStorage'

interface AuthContextValue {
  session: Session | null
  /** Agent API: the local agent, or (central mode) the selected node through the Central Manager */
  api: Api | null
  /** Fleet API (central mode only) */
  central: CentralApi | null
  /** Selected node (central mode) */
  node: string | null
  selectNode: (node: string | null) => void
  login: (token: string, remember: boolean) => Promise<void>
  loginCentral: (username: string, password: string, remember: boolean) => Promise<void>
  enterDemo: () => void
  logout: () => void
}
const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState(readSession)
  const [node, setNode] = useState<string | null>(readNode)
  const clearSession = useCallback(() => {
    setSession(null)
    storeSession(null)
    queryClient.clear()
  }, [])

  const onUnauthorized = useCallback(() => {
    clearSession()
    toast.error('Your session was rejected or expired. Please sign in again.')
  }, [clearSession])

  const central = useMemo(
    () =>
      session?.mode === 'central'
        ? centralService(createHttpClient(session, onUnauthorized))
        : null,
    [session, onUnauthorized],
  )

  const api = useMemo(() => {
    if (!session) return null
    if (session.mode === 'central') {
      if (!node) return null
      return createApi(
        createHttpClient(session, onUnauthorized, undefined, `/nodes/${pathId(node)}/agent`),
      )
    }
    return createApi(
      createHttpClient(
        session,
        onUnauthorized,
        session.mode === 'demo' ? createLazyDemoTransport() : undefined,
      ),
    )
  }, [session, node, onUnauthorized])

  const selectNode = useCallback((next: string | null) => {
    queryClient.clear() // never show one node's data under another node's name
    storeNode(next)
    setNode(next)
  }, [])

  async function login(token: string, remember: boolean) {
    const next: Session = { mode: 'live', token: token.trim() }
    // Do not establish a session until a protected request verifies the token.
    await createApi(createHttpClient(next, () => {})).system.status()
    queryClient.clear()
    storeSession(next, remember)
    setSession(next)
  }

  async function loginCentral(username: string, password: string, remember: boolean) {
    const result = await centralLogin(username.trim(), password)
    const next: Session = {
      mode: 'central',
      token: result.token,
      user: { username: result.user.username, isAdmin: result.user.is_admin },
    }
    queryClient.clear()
    storeSession(next, remember)
    setSession(next)
  }

  function enterDemo() {
    queryClient.clear()
    storeSession(null)
    setSession({ mode: 'demo', token: '' })
  }

  function logout() {
    if (central) central.logout().catch(() => {})
    clearSession()
  }

  return (
    <AuthContext.Provider
      value={{ session, api, central, node, selectNode, login, loginCentral, enterDemo, logout }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be inside AuthProvider')
  return value
}

export function useApi(): Api {
  const { api } = useAuth()
  if (!api) throw new Error('API access requires an authenticated session (and a selected node)')
  return api
}

export function useCentral(): CentralApi {
  const { central } = useAuth()
  if (!central) throw new Error('Central Manager access requires a central session')
  return central
}
