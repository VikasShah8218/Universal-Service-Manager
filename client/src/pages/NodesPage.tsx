import { useState, type FormEvent } from 'react'
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  Layers,
  Plus,
  RefreshCw,
  Server,
  Trash2,
} from 'lucide-react'
import { useNavigate } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useAuth, useCentral } from '@/features/login/AuthProvider'
import { PageHeader, Panel, PanelHeader } from '@/components/ui/Panel'
import { Button } from '@/components/ui/Button'
import { EmptyState, ErrorState, LoadingState } from '@/components/ui/Feedback'
import { Modal } from '@/components/ui/Modal'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { MetricCard } from '@/components/common/MetricCard'
import { errorMessage, formatTime, formatUptime } from '@/lib/format'
import type { EnrollmentToken, FleetNode } from '@/types/central'

function Usage({ label, value }: { label: string; value: number | null | undefined }) {
  const pct = value == null ? null : Math.max(0, Math.min(100, value))
  const tone =
    pct == null ? 'bg-muted' : pct > 90 ? 'bg-danger' : pct > 75 ? 'bg-warning' : 'bg-primary'
  return (
    <div className="min-w-0">
      <div className="mb-1 flex justify-between text-[10px] text-muted">
        <span>{label}</span>
        <span className="font-mono">{pct == null ? '—' : `${pct.toFixed(0)}%`}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-background/70">
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${pct ?? 0}%` }} />
      </div>
    </div>
  )
}

function NodeCard({
  node,
  selected,
  admin,
  onOpen,
  onRemove,
}: {
  node: FleetNode
  selected: boolean
  admin: boolean
  onOpen: () => void
  onRemove: () => void
}) {
  const hb = node.status === 'offline' ? null : node.heartbeat
  const svc = node.services
  return (
    <Panel className={selected ? 'ring-1 ring-primary/60' : ''}>
      <div className="flex items-start gap-3 border-b border-border/60 p-4">
        <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
          <Server className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-sm font-semibold">{node.name}</h3>
            <StatusBadge state={node.status.toUpperCase()} />
          </div>
          <p className="mt-1 truncate text-[11px] text-muted">
            {node.hostname || '—'} · {node.os || '?'} {node.arch} · agent{' '}
            {node.agent_version || '?'}
          </p>
        </div>
      </div>
      <div className="space-y-3 p-4">
        <div className="grid grid-cols-2 gap-3">
          <Usage label="CPU" value={hb?.cpu_percent} />
          <Usage label="Memory" value={hb?.memory_percent} />
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
          <span>
            <span className="text-foreground">{svc.healthy}</span>/{svc.total} services healthy
          </span>
          {svc.failing > 0 && <span className="text-danger">{svc.failing} failing</span>}
          <span>{node.projects} projects</span>
          {node.status === 'offline' ? (
            <span>last seen {node.last_seen_at ? formatTime(node.last_seen_at) : 'never'}</span>
          ) : (
            hb && <span>agent up {formatUptime(hb.uptime_s)}</span>
          )}
        </div>
        {Object.keys(node.labels).length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(node.labels).map(([k, v]) => (
              <span
                key={k}
                className="rounded-full border border-border bg-background/50 px-2 py-0.5 font-mono text-[10px] text-muted"
              >
                {k}={v}
              </span>
            ))}
          </div>
        )}
        <div className="flex gap-2 pt-1">
          <Button variant={selected ? 'secondary' : 'primary'} className="flex-1" onClick={onOpen}>
            {selected ? 'Selected' : 'Open'} <ArrowRight />
          </Button>
          {admin && (
            <Button variant="ghost" aria-label={`Remove ${node.name}`} onClick={onRemove}>
              <Trash2 />
            </Button>
          )}
        </div>
      </div>
    </Panel>
  )
}

function AddNodeDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const central = useCentral()
  const [name, setName] = useState('')
  const [labels, setLabels] = useState('')
  const [result, setResult] = useState<EnrollmentToken | null>(null)
  const [copied, setCopied] = useState(false)
  const create = useMutation({
    mutationFn: () =>
      central.enrollmentToken({
        name: name.trim() || undefined,
        labels: Object.fromEntries(
          labels
            .split(',')
            .map((pair) => pair.split('=').map((part) => part.trim()))
            .filter(([k, v]) => k && v),
        ),
      }),
    onSuccess: setResult,
    onError: (error) => toast.error(errorMessage(error)),
  })
  function close() {
    setResult(null)
    setName('')
    setLabels('')
    setCopied(false)
    onClose()
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    create.mutate()
  }
  return (
    <Modal
      open={open}
      onClose={close}
      title="Add a node"
      description="Creates a one-time token. Run the command on the new server, where the USM agent is running."
    >
      {result ? (
        <div className="space-y-4">
          <p className="text-xs text-muted">
            Valid until {formatTime(result.expires_at)}, single use. From the agent&apos;s{' '}
            <code>service_manager</code> folder on the node:
          </p>
          <pre className="overflow-x-auto rounded-lg border border-border bg-background/70 p-3 font-mono text-[11px] whitespace-pre-wrap">
            {result.command}
          </pre>
          <div className="flex gap-2">
            <Button
              variant="primary"
              onClick={() => {
                void navigator.clipboard?.writeText(result.command)
                setCopied(true)
              }}
            >
              {copied ? <Check /> : <Copy />} {copied ? 'Copied' : 'Copy command'}
            </Button>
            <Button onClick={close}>Done</Button>
          </div>
          <p className="text-[11px] text-muted">The node appears here as soon as it connects.</p>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <div>
            <label htmlFor="node-name" className="field-label">
              Node name (optional)
            </label>
            <input
              id="node-name"
              className="field"
              placeholder="defaults to the server's hostname"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="node-labels" className="field-label">
              Labels (optional)
            </label>
            <input
              id="node-labels"
              className="field font-mono"
              placeholder="role=nvr, site=office"
              value={labels}
              onChange={(e) => setLabels(e.target.value)}
            />
          </div>
          <Button type="submit" variant="primary" pending={create.isPending} className="w-full">
            Create enrollment token
          </Button>
        </form>
      )}
    </Modal>
  )
}

export function NodesPage() {
  const central = useCentral()
  const { session, node: selected, selectNode } = useAuth()
  const admin = !!session?.user?.isAdmin
  const navigate = useNavigate()
  const client = useQueryClient()
  const [adding, setAdding] = useState(false)
  const nodes = useQuery({
    queryKey: ['central', 'nodes'],
    queryFn: ({ signal }) => central.nodes(signal),
    refetchInterval: 5000,
  })
  const overview = useQuery({
    queryKey: ['central', 'overview'],
    queryFn: ({ signal }) => central.overview(signal),
    refetchInterval: 5000,
  })
  const remove = useMutation({
    mutationFn: (ref: string) => central.removeNode(ref),
    onSuccess: async (_, ref) => {
      toast.success(`Node ${ref} removed`)
      if (selected === ref) selectNode(null)
      await client.invalidateQueries({ queryKey: ['central'] })
    },
    onError: (error) => toast.error(errorMessage(error)),
  })
  const ov = overview.data

  return (
    <>
      <PageHeader
        title="Nodes"
        description="Every server connected to this Central Manager. Open one to manage its projects and services."
        actions={
          <>
            <Button pending={nodes.isFetching} onClick={() => void nodes.refetch()}>
              <RefreshCw />
              Refresh
            </Button>
            {admin && (
              <Button variant="primary" onClick={() => setAdding(true)}>
                <Plus />
                Add node
              </Button>
            )}
          </>
        }
      />
      {ov && (
        <div className="mb-5 grid gap-3 sm:grid-cols-3">
          <MetricCard
            label="Nodes online"
            value={`${ov.nodes_online}/${ov.nodes_total}`}
            hint="connected agents"
            icon={Server}
            tone={ov.nodes_online < ov.nodes_total ? 'warning' : 'success'}
          />
          <MetricCard
            label="Services healthy"
            value={`${ov.services_healthy}/${ov.services_total}`}
            hint="across all nodes"
            icon={Layers}
            tone="success"
          />
          <MetricCard
            label="Need attention"
            value={ov.services_failing}
            hint="failed, unhealthy or restarting"
            icon={AlertTriangle}
            tone={ov.services_failing ? 'warning' : 'info'}
          />
        </div>
      )}
      {ov && ov.failing.length > 0 && (
        <Panel className="mb-5">
          <PanelHeader title="Needs attention" />
          <ul className="divide-y divide-border/60">
            {ov.failing.map((f) => (
              <li
                key={`${f.node}/${f.project}/${f.service}`}
                className="flex flex-wrap items-center gap-3 px-4 py-2.5 text-xs"
              >
                <StatusBadge state={f.state} />
                <span className="font-medium">
                  {f.node} / {f.project} / {f.service}
                </span>
                <span className="truncate text-muted">{f.message}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {nodes.isPending ? (
        <LoadingState label="Loading nodes…" />
      ) : nodes.error ? (
        <ErrorState error={nodes.error} retry={() => void nodes.refetch()} />
      ) : nodes.data && nodes.data.length ? (
        <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {nodes.data.map((n) => (
            <NodeCard
              key={n.id}
              node={n}
              admin={admin}
              selected={selected === n.name}
              onOpen={() => {
                if (selected !== n.name) selectNode(n.name)
                navigate('/')
              }}
              onRemove={() => {
                if (
                  confirm(`Remove node "${n.name}"? Its services keep running, but it disconnects.`)
                )
                  remove.mutate(n.name)
              }}
            />
          ))}
        </div>
      ) : (
        <EmptyState
          title="No nodes yet"
          description={
            admin
              ? 'Add a node: create an enrollment token and run the command on the server.'
              : 'Ask an administrator to add nodes.'
          }
        />
      )}
      <AddNodeDialog open={adding} onClose={() => setAdding(false)} />
    </>
  )
}
