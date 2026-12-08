"""Link to the Central Manager.

The agent dials OUT to central (no inbound port needed on the node), keeps one
WebSocket open and:
  * sends hello, then heartbeats and status reports (all projects/services),
  * answers `http_request` frames by running them against its own local REST API
    (in-process, no network), so central can do anything the local API can,
  * reconnects with backoff forever; services keep running while disconnected.
"""

from __future__ import annotations

import asyncio
import logging
import platform
import random
import socket
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import psutil
import websockets
from websockets.exceptions import InvalidStatus

from app.node_sync.identity import NodeIdentity, load_identity, save_identity
from settings.settings import settings
from usm_common import protocol as p
from utilities.security import get_token

logger = logging.getLogger("usm.node_sync")

BOOT_ID = uuid.uuid4().hex
STARTED = time.monotonic()
MIN_STATUS_GAP_S = 1.0


def os_name() -> str:
    s = platform.system().lower()
    return {"windows": "windows", "linux": "linux", "darwin": "darwin"}.get(s, "linux")


def build_hello(identity: NodeIdentity) -> p.Hello:
    vm = psutil.virtual_memory()
    disks: dict[str, float] = {}
    for part in psutil.disk_partitions(all=False):
        try:
            disks[part.mountpoint] = round(psutil.disk_usage(part.mountpoint).free / 1e9, 1)
        except (PermissionError, OSError):
            continue
    return p.Hello(
        agent_version=settings.VERSION, protocol_versions=sorted(p.SUPPORTED_VERSIONS), node_id=identity.node_id,
        boot_id=BOOT_ID, hostname=socket.gethostname(), os=os_name(), os_version=platform.version(),
        arch=platform.machine().lower(), executors=["process"],
        runtimes={"python": [platform.python_version()]},
        resources=p.NodeResources(cpu_cores=psutil.cpu_count() or 1, memory_mb=vm.total // 2**20,
                                  disk_free_gb=disks),
        labels=settings.NODE_LABELS,
    )


class NodeLink:
    def __init__(self, identity: NodeIdentity, app: Any):
        self.identity = identity
        self.app = app
        self.connected = False
        self.connected_since: datetime | None = None
        self.last_error: str | None = None
        self._ws = None
        self._send_lock = asyncio.Lock()
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        self._task = asyncio.create_task(self.run(), name="node-link")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self.connected = False

    def state(self) -> dict:
        return {
            "enrolled": True,
            **self.identity.public(),
            "connected": self.connected,
            "connected_since": self.connected_since,
            "last_error": self.last_error,
        }

    # ------------------------------------------------------------------ connection loop
    async def run(self) -> None:
        backoff = 1.0
        while True:
            started = time.monotonic()
            try:
                await self._session()
                self.last_error = "connection closed"
            except asyncio.CancelledError:
                raise
            except InvalidStatus as e:
                code = e.response.status_code
                self.last_error = (f"central rejected this node (HTTP {code}): it was removed or its secret "
                                   "is wrong; enroll again" if code in (401, 403) else f"HTTP {code}")
                backoff = max(backoff, 60.0)
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
            finally:
                if self.connected:
                    logger.info("disconnected from central %s", self.identity.server)
                self.connected, self.connected_since, self._ws = False, None, None
            if time.monotonic() - started > 60:
                backoff = 1.0
            delay = backoff * random.uniform(0.8, 1.2)
            logger.warning("central link: %s; retrying in %.0fs", self.last_error, delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, settings.CENTRAL_RECONNECT_MAX_S)

    async def _session(self) -> None:
        headers = {"X-USM-Node-Id": self.identity.node_id, "Authorization": f"Bearer {self.identity.node_secret}"}
        async with websockets.connect(self.identity.ws_url, additional_headers=headers, max_size=p.MAX_FRAME_BYTES,
                                      open_timeout=15, ping_interval=20, ping_timeout=20) as ws:
            self._ws = ws
            await self._send(build_hello(self.identity))
            welcome = p.decode(await asyncio.wait_for(ws.recv(), 15)).parsed()
            if not isinstance(welcome, p.Welcome):
                raise p.ProtocolError(f"expected welcome, got {welcome.TYPE}")
            self.connected, self.connected_since, self.last_error = True, datetime.now(UTC), None
            logger.info("connected to central %s as node '%s'", self.identity.server, self.identity.name)
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", timeout=None) as local:
                tasks = [
                    asyncio.create_task(self._heartbeats(welcome.heartbeat_interval_s), name="node-heartbeat"),
                    asyncio.create_task(self._status_reports(welcome.metrics_interval_s), name="node-status"),
                    asyncio.create_task(self._receive(ws, local), name="node-receive"),
                ]
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for t in done:
                        t.result()  # re-raise the reason the session ended
                finally:
                    for t in tasks:
                        t.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

    async def _send(self, payload: p.Payload) -> None:
        ws = self._ws
        if ws is None:
            raise ConnectionError("not connected")
        async with self._send_lock:
            await ws.send(p.encode(p.make(payload)))

    # ------------------------------------------------------------------ outgoing
    async def _heartbeats(self, interval: float) -> None:
        psutil.cpu_percent(None)
        while True:
            await self._send(self._heartbeat())
            await asyncio.sleep(interval)

    def _heartbeat(self) -> p.Heartbeat:
        from app.runtime.services import get_engine

        total = healthy = 0
        try:
            for proj in get_engine().status()["projects"]:
                for svc in proj["services"]:
                    total += 1
                    healthy += svc["state"] == "HEALTHY"
        except RuntimeError:
            pass
        load = None
        if hasattr(psutil, "getloadavg") and os_name() != "windows":
            load = round(psutil.getloadavg()[0], 2)
        return p.Heartbeat(uptime_s=round(time.monotonic() - STARTED, 1), load1=load,
                           cpu_percent=psutil.cpu_percent(None), memory_percent=psutil.virtual_memory().percent,
                           components_total=total, components_healthy=int(healthy))

    async def _status_reports(self, interval: float) -> None:
        from app.runtime.services import get_engine

        while True:
            try:
                changed = get_engine().change_event()  # before reading state: changes during send count
            except RuntimeError:
                changed = asyncio.Event()
            await self._send(await self._status())
            await asyncio.sleep(MIN_STATUS_GAP_S)  # coalesce bursts of changes
            try:
                await asyncio.wait_for(changed.wait(), max(interval - MIN_STATUS_GAP_S, 1.0))
            except TimeoutError:
                pass

    async def _status(self) -> p.StatusReport:
        from app.runtime.schemas import SystemStatusOut
        from app.runtime.services import get_engine

        try:
            raw = await asyncio.to_thread(get_engine().status, True)
        except RuntimeError:
            return p.StatusReport()
        doc = SystemStatusOut.model_validate(raw).model_dump(mode="json")
        projects = doc.pop("projects")
        return p.StatusReport(projects=projects, system=doc, management_mode="managed")

    # ------------------------------------------------------------------ incoming
    async def _receive(self, ws, local: httpx.AsyncClient) -> None:
        handlers: set[asyncio.Task] = set()
        try:
            async for raw in ws:
                try:
                    msg = p.decode(raw).parsed()
                except p.ProtocolError as e:
                    logger.warning("bad frame from central: %s", e)
                    continue
                if isinstance(msg, p.HttpRequest):
                    t = asyncio.create_task(self._handle_http(msg, local))
                    handlers.add(t)
                    t.add_done_callback(handlers.discard)
        finally:
            for t in handlers:
                t.cancel()

    async def _handle_http(self, req: p.HttpRequest, local: httpx.AsyncClient) -> None:
        headers = {"X-USM-Token": get_token(), "X-USM-Client": req.actor[:40]}
        if req.content_type:
            headers["Content-Type"] = req.content_type
        url = "/api/v1/" + req.path.lstrip("/")
        if req.query:
            url += "?" + req.query
        try:
            r = await asyncio.wait_for(local.request(req.method, url, content=req.body, headers=headers),
                                       req.timeout_s)
            resp = p.HttpResponse(request_id=req.request_id, status=r.status_code, body=r.text,
                                  content_type=r.headers.get("content-type"))
        except TimeoutError:
            resp = p.HttpResponse(request_id=req.request_id, status=504, content_type="application/json",
                                  body='{"detail": "agent: request timed out"}')
        except Exception as e:
            logger.exception("proxied request %s %s failed", req.method, url)
            resp = p.HttpResponse(request_id=req.request_id, status=500, content_type="application/json",
                                  body=f'{{"detail": "agent error: {type(e).__name__}"}}')
        if len(resp.body.encode("utf-8")) > p.MAX_FRAME_BYTES - 64 * 1024:
            resp = p.HttpResponse(request_id=req.request_id, status=413, content_type="application/json",
                                  body='{"detail": "response too large for the central link"}')
        try:
            await self._send(resp)
        except Exception as e:
            logger.debug("could not send response: %s", e)


# ---------------------------------------------------------------------- module state

_link: NodeLink | None = None


def current_link() -> NodeLink | None:
    return _link


def start_link(app: Any) -> NodeLink | None:
    """Start the central link if this node is enrolled (called from the lifespan)."""
    global _link
    identity = load_identity()
    if identity is None:
        return None
    _link = NodeLink(identity, app)
    _link.start()
    return _link


async def stop_link() -> None:
    global _link
    if _link is not None:
        await _link.stop()
        _link = None


async def enroll(app: Any, server: str, token: str, name: str | None) -> NodeIdentity:
    """Exchange a one-time token for a node identity, save it and connect right away."""
    server = server.rstrip("/")
    body = {"token": token, "hostname": socket.gethostname(), "name": name, "labels": settings.NODE_LABELS}
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        r = await client.post(f"{server}/api/v1/enroll", json=body)
    if r.status_code != 200:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise ValueError(f"central refused enrollment (HTTP {r.status_code}): {detail}")
    data = r.json()
    identity = NodeIdentity(server=server, node_id=data["node_id"], node_secret=data["node_secret"],
                            name=data["name"])
    await stop_link()
    save_identity(identity)
    start_link(app)
    return identity
