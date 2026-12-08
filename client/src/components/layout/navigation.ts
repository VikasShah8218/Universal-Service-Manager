import {
  Activity,
  Folder,
  LayoutDashboard,
  Layers,
  Server,
  Settings,
  Terminal,
  Wrench,
} from 'lucide-react'

/** Shown only when signed in to a Central Manager. */
export const centralNavigation = [{ to: '/nodes', label: 'Nodes', icon: Server }]

export const navigation = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/projects', label: 'Projects', icon: Folder },
  { to: '/services', label: 'Services', icon: Layers },
  { to: '/logs', label: 'Logs', icon: Terminal },
  { to: '/events', label: 'Events & audit', icon: Activity },
  { to: '/tools', label: 'Tools', icon: Wrench },
  { to: '/settings', label: 'Settings', icon: Settings },
]
