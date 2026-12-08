"""WebSocket endpoint agents connect to:  ws(s)://central/agent/v1/connect

Auth headers:  X-USM-Node-Id: <node id>   Authorization: Bearer <node secret>
First frame from the agent must be `hello`; central answers `welcome`.
"""

import asyncio
import hmac
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.audit.services import audit
from app.gateway.hub import NodeConnection, hub
from app.nodes.models import Node
from app.nodes.services import secret_hash
from settings.settings import settings
from usm_common import protocol as p

logger = logging.getLogger("usm.central.gateway")
router = APIRouter()

HELLO_TIMEOUT_S = 10


async def _authenticate(ws: WebSocket) -> Node | None:
    node_id = ws.headers.get("x-usm-node-id", "")
    auth = ws.headers.get("authorization", "")
    if not node_id or not auth.lower().startswith("bearer "):
        return None
    node = await Node.get_or_none(id=node_id)
    if node is None or not hmac.compare_digest(node.secret_hash, secret_hash(auth[7:].strip())):
        return None
    return node


def _facts(hello: p.Hello) -> dict:
    return hello.model_dump(mode="json", exclude={"observed_generation"})


@router.websocket("/agent/v1/connect")
async def agent_connect(ws: WebSocket):
    node = await _authenticate(ws)
    if node is None:
        await ws.close(code=4401, reason="unknown node or wrong secret")  # before accept: HTTP 403
        return
    await ws.accept()
    try:
        env = p.decode(await asyncio.wait_for(ws.receive_text(), HELLO_TIMEOUT_S))
        hello = env.parsed()
        if not isinstance(hello, p.Hello) or hello.node_id != node.id:
            raise p.ProtocolError("first message must be hello for this node")
        version = p.negotiate(hello.protocol_versions)
    except (TimeoutError, p.ProtocolError, WebSocketDisconnect) as e:
        logger.warning("node %s: handshake failed: %s", node.name, e)
        await ws.close(code=4400, reason=str(e)[:120] or "handshake failed")
        return

    now = datetime.now(UTC)
    node.hostname, node.os, node.os_version, node.arch = hello.hostname, hello.os, hello.os_version, hello.arch
    node.agent_version, node.facts, node.last_seen_at = hello.agent_version, _facts(hello), now
    if hello.labels and not node.labels:
        node.labels = hello.labels
    await node.save()

    conn = NodeConnection(node.id, node.name, ws, hello, version)
    await hub.register(conn)
    await conn.send(p.Welcome(protocol_version=version, server_version=settings.VERSION, node_id=node.id,
                              heartbeat_interval_s=settings.HEARTBEAT_INTERVAL_S,
                              metrics_interval_s=settings.STATUS_INTERVAL_S))
    logger.info("node %s connected (agent %s, %s)", node.name, hello.agent_version, hello.hostname)
    await audit(f"node:{node.name}", "node.connect", node.name, detail=f"agent {hello.agent_version}")

    try:
        while True:
            raw = await ws.receive_text()
            conn.touch()
            try:
                env = p.decode(raw)
                msg = env.parsed()
            except p.ProtocolError as e:
                logger.warning("node %s sent a bad frame: %s", node.name, e)
                continue
            await _dispatch(node, conn, msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("node %s: connection error", node.name)
    finally:
        current = hub.unregister(conn)
        await Node.filter(id=node.id).update(last_seen_at=datetime.now(UTC))
        if current:
            logger.info("node %s disconnected", node.name)
            await audit(f"node:{node.name}", "node.disconnect", node.name)


async def _dispatch(node: Node, conn: NodeConnection, msg: p.Payload) -> None:
    now = datetime.now(UTC)
    if isinstance(msg, p.HttpResponse):
        conn.resolve(msg)
    elif isinstance(msg, p.Heartbeat):
        conn.heartbeat = msg.model_dump(mode="json")
        await Node.filter(id=node.id).update(last_seen_at=now, last_heartbeat=conn.heartbeat)
    elif isinstance(msg, p.StatusReport):
        status = {"system": msg.system, "projects": msg.projects, "management_mode": msg.management_mode}
        await Node.filter(id=node.id).update(last_seen_at=now, last_status=status, last_status_at=now)
    # other message types (events, metrics, ...) arrive in later milestones
