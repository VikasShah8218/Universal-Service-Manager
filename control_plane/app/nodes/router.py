from fastapi import APIRouter, Depends, Request

from app.audit.services import audit
from app.auth.models import User
from app.auth.services import current_user, require_admin
from app.gateway.hub import hub
from app.nodes.models import EnrollmentToken, Node
from app.nodes.schemas import (
    EnrollIn,
    EnrollmentTokenIn,
    EnrollmentTokenOut,
    EnrollOut,
    NodeDetailOut,
    NodeOut,
    NodeUpdateIn,
    OverviewOut,
)
from app.nodes.services import (
    create_enrollment_token,
    enroll,
    node_summary,
    resolve_node,
    service_counts,
    unique_name,
)

router = APIRouter(prefix="/api/v1", tags=["Nodes"])


@router.get("/overview", response_model=OverviewOut)
async def overview(_: User = Depends(current_user)):
    nodes = await Node.all()
    summaries = [node_summary(n) for n in nodes]
    failing = []
    for n in nodes:
        for proj in (n.last_status or {}).get("projects", []):
            for svc in proj.get("services", []):
                if svc.get("state") in ("FAILED", "UNHEALTHY", "BACKOFF", "BLOCKED"):
                    failing.append({"node": n.name, "project": proj.get("id"), "service": svc.get("id"),
                                    "state": svc.get("state"), "message": svc.get("message", "")})
    counts = [service_counts(n) for n in nodes]
    return {
        "nodes_total": len(nodes),
        "nodes_online": sum(1 for s in summaries if s["status"] == "online"),
        "services_total": sum(c["total"] for c in counts),
        "services_healthy": sum(c["healthy"] for c in counts),
        "services_failing": sum(c["failing"] for c in counts),
        "failing": failing,
    }


@router.get("/nodes", response_model=list[NodeOut])
async def list_nodes(_: User = Depends(current_user)):
    return [node_summary(n) for n in await Node.all().order_by("name")]


@router.get("/nodes/{node_ref}", response_model=NodeDetailOut)
async def get_node(node_ref: str, _: User = Depends(current_user)):
    node = await resolve_node(node_ref)
    return {**node_summary(node), "facts": node.facts, "last_status": node.last_status,
            "last_status_at": node.last_status_at}


@router.patch("/nodes/{node_ref}", response_model=NodeOut)
async def update_node(node_ref: str, body: NodeUpdateIn, admin: User = Depends(require_admin)):
    node = await resolve_node(node_ref)
    if body.name and body.name != node.name:
        node.name = await unique_name(body.name)
        conn = hub.get(node.id)
        if conn:
            conn.name = node.name
    if body.labels is not None:
        node.labels = body.labels
    await node.save()
    await audit(f"user:{admin.username}", "node.update", node.name, detail=body.model_dump_json(exclude_none=True))
    return node_summary(node)


@router.delete("/nodes/{node_ref}", status_code=204)
async def delete_node(node_ref: str, admin: User = Depends(require_admin)):
    """Forget a node and cut its connection (its secret stops working). Services on it keep running."""
    node = await resolve_node(node_ref)
    await hub.disconnect(node.id, "node removed from central")
    await node.delete()
    await audit(f"user:{admin.username}", "node.delete", node.name)


@router.post("/enrollment-tokens", response_model=EnrollmentTokenOut, status_code=201)
async def new_enrollment_token(body: EnrollmentTokenIn, request: Request, admin: User = Depends(require_admin)):
    token, expires = await create_enrollment_token(admin.username, body.name, body.labels, body.expires_hours)
    server = str(request.base_url).rstrip("/")
    await audit(f"user:{admin.username}", "node.enrollment_token", body.name or "-")
    return {"token": token, "expires_at": expires,
            "command": f"py cli.py enroll --server {server} --token {token}"}


@router.get("/enrollment-tokens")
async def list_enrollment_tokens(_: User = Depends(require_admin)):
    rows = await EnrollmentToken.all().order_by("-id").limit(100)
    return [{"id": r.id, "name": r.name, "labels": r.labels, "created_by": r.created_by, "created_at": r.created_at,
             "expires_at": r.expires_at, "used_at": r.used_at, "node_id": r.node_id} for r in rows]


@router.post("/enroll", response_model=EnrollOut, tags=["Agent"])
async def enroll_node(body: EnrollIn):
    """Called by `usm enroll` on the node. Exchanges a one-time token for a node identity."""
    node, secret = await enroll(body.token, body.hostname, body.name, body.labels)
    await audit(f"node:{node.name}", "node.enroll", node.name, detail=f"hostname {body.hostname}")
    return {"node_id": node.id, "node_secret": secret, "name": node.name}
