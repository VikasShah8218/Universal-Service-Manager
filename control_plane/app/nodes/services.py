import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status

from app.gateway.hub import hub
from app.nodes.models import EnrollmentToken, Node
from settings.settings import settings
from usm_common.ids import new_ulid


def secret_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")
    return (s or "node")[:64]


async def unique_name(wanted: str) -> str:
    base = slug(wanted)
    name, n = base, 1
    while await Node.exists(name=name):
        n += 1
        name = f"{base[:60]}-{n}"
    return name


async def resolve_node(ref: str) -> Node:
    """Find a node by id or by name."""
    node = await Node.get_or_none(id=ref) or await Node.get_or_none(name=ref)
    if node is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"node '{ref}' not found")
    return node


async def create_enrollment_token(created_by: str, name: str | None, labels: dict[str, str],
                                  hours: float | None) -> tuple[str, datetime]:
    token = "enr_" + secrets.token_urlsafe(24)
    expires = datetime.now(UTC) + timedelta(hours=hours or settings.ENROLL_TOKEN_HOURS)
    await EnrollmentToken.create(token_hash=secret_hash(token), name=name, labels=labels, created_by=created_by,
                                 expires_at=expires)
    return token, expires


async def enroll(token: str, hostname: str, name: str | None, labels: dict[str, str]) -> tuple[Node, str]:
    row = await EnrollmentToken.get_or_none(token_hash=secret_hash(token))
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or row.expires_at < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "enrollment token is invalid, expired or already used")
    node_secret = secrets.token_urlsafe(32)
    node = await Node.create(
        id=new_ulid(), name=await unique_name(row.name or name or hostname), hostname=hostname,
        labels={**labels, **row.labels}, secret_hash=secret_hash(node_secret),
    )
    row.used_at, row.node_id = now, node.id
    await row.save(update_fields=["used_at", "node_id"])
    return node, node_secret


def connection_state(node: Node) -> tuple[str, Any]:
    """online | stale | offline, plus the live connection (if any)."""
    conn = hub.get(node.id)
    if conn is None:
        return "offline", None
    if conn.silent_s > settings.STALE_AFTER_S:
        return "stale", conn
    return "online", conn


def service_counts(node: Node) -> dict[str, int]:
    total = running = failed = 0
    for proj in (node.last_status or {}).get("projects", []):
        for svc in proj.get("services", []):
            total += 1
            if svc.get("state") == "HEALTHY":
                running += 1
            elif svc.get("state") in ("FAILED", "UNHEALTHY", "BACKOFF", "BLOCKED"):
                failed += 1
    return {"total": total, "healthy": running, "failing": failed}


def node_summary(node: Node) -> dict[str, Any]:
    state, conn = connection_state(node)
    projects = (node.last_status or {}).get("projects", [])
    return {
        "id": node.id,
        "name": node.name,
        "hostname": node.hostname,
        "os": node.os,
        "os_version": node.os_version,
        "arch": node.arch,
        "agent_version": node.agent_version,
        "labels": node.labels,
        "status": state,
        "connected_since": conn.connected_at if conn else None,
        "last_seen_at": node.last_seen_at,
        "heartbeat": (conn.heartbeat if conn and conn.heartbeat else node.last_heartbeat),
        "projects": len(projects),
        "services": service_counts(node),
        "enrolled_at": node.enrolled_at,
    }
