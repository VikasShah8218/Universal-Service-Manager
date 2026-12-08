"""Node API proxy:  /api/v1/nodes/{node}/agent/<path>  ->  the agent's own /api/v1/<path>

The request travels down the node's WebSocket; the agent runs it against its local
REST API and sends the answer back. So every agent feature (status, projects,
start/stop, logs, trains, events, tools) is available remotely, unchanged.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.audit.services import audit
from app.auth.models import User
from app.auth.services import current_user
from app.gateway.hub import NodeOffline, NodeTimeout, hub
from app.nodes.services import resolve_node
from settings.settings import settings
from usm_common import protocol as p
from usm_common.ids import new_ulid

router = APIRouter(prefix="/api/v1", tags=["Node API proxy"])

MAX_BODY = 2 * 1024 * 1024


@router.api_route("/nodes/{node_ref}/agent/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy(node_ref: str, path: str, request: Request, user: User = Depends(current_user)):
    method = request.method.upper()
    if method != "GET" and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "read-only user: changes need admin rights")
    if ".." in path.split("/"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid path")
    node = await resolve_node(node_ref)
    conn = hub.get(node.id)
    if conn is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"node '{node.name}' is offline")

    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "request body too large")
    req = p.HttpRequest(
        request_id=new_ulid(), method=method, path=path, query=request.url.query,
        body=raw.decode("utf-8", errors="replace") if raw else None,
        content_type=request.headers.get("content-type"), actor=f"central:{user.username}",
        timeout_s=settings.PROXY_TIMEOUT_S,
    )
    try:
        resp = await conn.request(req)
    except NodeOffline:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"node '{node.name}' disconnected") from None
    except NodeTimeout as e:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, str(e)) from None
    if method != "GET":
        await audit(f"user:{user.username}", "node.request", f"{node.name}:{method} /{path}",
                    outcome="ok" if resp.status < 400 else f"http {resp.status}")
    return Response(content=resp.body, status_code=resp.status, media_type=resp.content_type)
