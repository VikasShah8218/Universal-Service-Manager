# usm_common

The contract shared by the USM **node agent** (`service_manager/`) and the **Central Manager** (`control_plane/`).

| Module | Contents |
|---|---|
| `usm_common.spec` | Pydantic models: probes, policies, command trains, `ServiceSpec`/`ProjectSpec` (local projects), `ComponentSpec`/`AppSpec` (`usm.app.yaml`), sources, runtimes, placement |
| `usm_common.hashing` | Canonical JSON and `spec_hash` (decides whether a component must be redeployed) |
| `usm_common.protocol` | Message envelope and typed payloads of the agent ↔ central WebSocket channel |
| `usm_common.graph` | Dependency graph helpers (topological layers, closures) |
| `usm_common.ids` | Sortable unique ids (ULID) |

Install for development (both the agent and central need it):

```
pip install -e usm_common[test]
pytest -q usm_common/tests
```

Rule: anything that crosses the agent ↔ central boundary is defined here first.
