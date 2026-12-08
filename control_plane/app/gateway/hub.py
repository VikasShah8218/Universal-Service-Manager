"""Live agent connections: one WebSocket per enrolled node.

Central never connects to nodes; agents dial in and keep the socket open. Requests
for a node (e.g. the API proxy) travel down that socket and are matched to their
reply by request_id.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket

from usm_common import protocol as p

logger = logging.getLogger("usm.central.gateway")


class NodeOffline(Exception):
    pass


class NodeTimeout(Exception):
    pass


class NodeConnection:
    def __init__(self, node_id: str, name: str, ws: WebSocket, hello: p.Hello, protocol_version: int):
        self.node_id = node_id
        self.name = name
        self.ws = ws
        self.hello = hello
        self.protocol_version = protocol_version
        self.connected_at = datetime.now(UTC)
        self.last_message = time.monotonic()
        self.heartbeat: dict[str, Any] | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._send_lock = asyncio.Lock()
        self.closed = False

    def touch(self) -> None:
        self.last_message = time.monotonic()

    @property
    def silent_s(self) -> float:
        return time.monotonic() - self.last_message

    async def send(self, payload: p.Payload, reply_to: str | None = None) -> p.Envelope:
        env = p.make(payload, reply_to=reply_to)
        async with self._send_lock:
            await self.ws.send_text(p.encode(env))
        return env

    async def request(self, req: p.HttpRequest) -> p.HttpResponse:
        if self.closed:
            raise NodeOffline(self.name)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req.request_id] = fut
        try:
            await self.send(req)
            return await asyncio.wait_for(fut, req.timeout_s + 2)
        except TimeoutError as e:
            raise NodeTimeout(f"node '{self.name}' did not answer within {req.timeout_s:g}s") from e
        finally:
            self._pending.pop(req.request_id, None)

    def resolve(self, resp: p.HttpResponse) -> None:
        fut = self._pending.get(resp.request_id)
        if fut is not None and not fut.done():
            fut.set_result(resp)

    def fail_pending(self) -> None:
        self.closed = True
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(NodeOffline(self.name))
        self._pending.clear()


class Hub:
    def __init__(self) -> None:
        self._conns: dict[str, NodeConnection] = {}

    def get(self, node_id: str) -> NodeConnection | None:
        return self._conns.get(node_id)

    def all(self) -> list[NodeConnection]:
        return list(self._conns.values())

    async def register(self, conn: NodeConnection) -> None:
        old = self._conns.get(conn.node_id)
        self._conns[conn.node_id] = conn
        if old is not None:
            logger.info("node %s reconnected; closing the previous connection", conn.name)
            old.fail_pending()
            try:
                await old.ws.close(code=4000, reason="replaced by a new connection")
            except Exception:
                pass

    def unregister(self, conn: NodeConnection) -> bool:
        """Remove `conn` (if it is still the current one). Returns True if it was."""
        conn.fail_pending()
        if self._conns.get(conn.node_id) is conn:
            del self._conns[conn.node_id]
            return True
        return False

    async def disconnect(self, node_id: str, reason: str) -> None:
        conn = self._conns.pop(node_id, None)
        if conn is not None:
            conn.fail_pending()
            try:
                await conn.ws.close(code=4403, reason=reason)
            except Exception:
                pass


hub = Hub()
