export type NodeStatus = 'online' | 'stale' | 'offline'

export interface NodeHeartbeat {
  uptime_s: number
  cpu_percent: number | null
  memory_percent: number | null
  load1: number | null
  components_total: number
  components_healthy: number
}

export interface FleetNode {
  id: string
  name: string
  hostname: string
  os: string
  os_version: string
  arch: string
  agent_version: string
  labels: Record<string, string>
  status: NodeStatus
  connected_since: string | null
  last_seen_at: string | null
  heartbeat: NodeHeartbeat | null
  projects: number
  services: { total: number; healthy: number; failing: number }
  enrolled_at: string
}

export interface FleetOverview {
  nodes_total: number
  nodes_online: number
  services_total: number
  services_healthy: number
  services_failing: number
  failing: { node: string; project: string; service: string; state: string; message: string }[]
}

export interface EnrollmentToken {
  token: string
  expires_at: string
  command: string
}

export interface LoginResult {
  token: string
  expires_at: string
  user: { id: number; username: string; is_admin: boolean; is_active: boolean }
}
