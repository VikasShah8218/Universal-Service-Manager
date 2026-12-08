import { describe, expect, it, vi } from 'vitest'
import { createHttpClient, pathId, type Transport } from '@/api/http'
import { createApi } from '@/api'
import { centralService } from '@/api/central'

const central = { mode: 'central' as const, token: 'usm_test', user: { username: 'admin', isAdmin: true } }

describe('Central Manager mode', () => {
  it('routes agent calls through the selected node with a bearer token', async () => {
    const transport = vi.fn<Transport>().mockResolvedValue(Response.json({}))
    const http = createHttpClient(central, vi.fn(), transport, `/nodes/${pathId('shah ho/1')}/agent`)
    await createApi(http).runtime.detail('shah-nvr', 'media-node')
    const [path, options] = transport.mock.calls[0]
    expect(path).toBe('/nodes/shah%20ho%2F1/agent/projects/shah-nvr/services/media-node')
    expect(options.headers).toMatchObject({ Authorization: 'Bearer usm_test' })
    expect(options.headers).not.toHaveProperty('X-USM-Token')
  })

  it('calls fleet endpoints without a node prefix', async () => {
    const transport = vi.fn<Transport>().mockResolvedValue(Response.json([]))
    await centralService(createHttpClient(central, vi.fn(), transport)).nodes()
    expect(transport.mock.calls[0][0]).toBe('/nodes')
  })

  it('reports an offline node with the message from central', async () => {
    const transport = vi
      .fn<Transport>()
      .mockResolvedValue(Response.json({ detail: "node 'edge' is offline" }, { status: 503 }))
    const http = createHttpClient(central, vi.fn(), transport, '/nodes/edge/agent')
    await expect(createApi(http).system.status()).rejects.toThrow("node 'edge' is offline")
  })
})
