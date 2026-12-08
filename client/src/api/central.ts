import type { HttpClient } from './http'
import { pathId } from './http'
import type { EnrollmentToken, FleetNode, FleetOverview, LoginResult } from '@/types/central'
import { ApiError } from './http'

/** Central Manager endpoints (fleet level). Agent endpoints go through `/nodes/{node}/agent`. */
export function centralService(http: HttpClient) {
  return {
    overview: (signal?: AbortSignal) => http.request<FleetOverview>('/overview', { signal }),
    nodes: (signal?: AbortSignal) => http.request<FleetNode[]>('/nodes', { signal }),
    node: (ref: string, signal?: AbortSignal) =>
      http.request<FleetNode>(`/nodes/${pathId(ref)}`, { signal }),
    removeNode: (ref: string) => http.request<void>(`/nodes/${pathId(ref)}`, { method: 'DELETE' }),
    enrollmentToken: (body: { name?: string; labels?: Record<string, string> }) =>
      http.request<EnrollmentToken>('/enrollment-tokens', { method: 'POST', body }),
    logout: () => http.request<void>('/auth/logout', { method: 'POST' }),
  }
}

export type CentralApi = ReturnType<typeof centralService>

export async function centralLogin(username: string, password: string): Promise<LoginResult> {
  let response: Response
  try {
    response = await fetch('/api/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
      signal: AbortSignal.timeout(20_000),
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the Central Manager. Check that it is running.')
  }
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: string } | null
    throw new ApiError(
      response.status,
      response.status === 404
        ? 'This address is not a Central Manager (no login endpoint).'
        : payload?.detail || `Login failed (HTTP ${response.status}).`,
    )
  }
  return (await response.json()) as LoginResult
}
