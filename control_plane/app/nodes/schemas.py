from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ServiceCounts(BaseModel):
    total: int
    healthy: int
    failing: int


class NodeOut(BaseModel):
    id: str
    name: str
    hostname: str
    os: str
    os_version: str
    arch: str
    agent_version: str
    labels: dict[str, str]
    status: Literal["online", "stale", "offline"]
    connected_since: datetime | None
    last_seen_at: datetime | None
    heartbeat: dict[str, Any] | None
    projects: int
    services: ServiceCounts
    enrolled_at: datetime


class NodeDetailOut(NodeOut):
    facts: dict[str, Any]
    last_status: dict[str, Any] | None
    last_status_at: datetime | None


class NodeUpdateIn(BaseModel):
    name: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    labels: dict[str, str] | None = None


class EnrollmentTokenIn(BaseModel):
    name: str | None = Field(None, max_length=64, description="node name (default: the agent's hostname)")
    labels: dict[str, str] = Field(default_factory=dict)
    expires_hours: float | None = Field(None, gt=0, le=24 * 30)


class EnrollmentTokenOut(BaseModel):
    token: str
    expires_at: datetime
    command: str  # what to run on the node


class EnrollIn(BaseModel):
    token: str
    hostname: str = Field(max_length=255)
    name: str | None = Field(None, max_length=64)
    labels: dict[str, str] = Field(default_factory=dict)


class EnrollOut(BaseModel):
    node_id: str
    node_secret: str
    name: str


class OverviewOut(BaseModel):
    nodes_total: int
    nodes_online: int
    services_total: int
    services_healthy: int
    services_failing: int
    failing: list[dict[str, Any]]  # [{node, project, service, state, message}]
