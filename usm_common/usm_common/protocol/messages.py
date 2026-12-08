"""Payloads of the agent <-> central WebSocket channel (see docs/v3-platform/03).

Each payload class declares its wire `TYPE`. Delivery classes:
    reliable    : id + ack + retry, receiver de-duplicates (desired_state, command, event, ...)
    best_effort : may be dropped under pressure (metrics, log chunks, heartbeat)
"""

from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from usm_common.spec.app import ComponentSpec

ManagementMode = Literal["standalone", "managed"]
Severity = Literal["debug", "info", "warning", "error", "critical"]


class Payload(BaseModel):
    # forward compatible: a newer peer may add fields an older one doesn't know
    model_config = ConfigDict(extra="ignore")
    TYPE: ClassVar[str]
    RELIABLE: ClassVar[bool] = False


# ---------------------------------------------------------------- session


class DockerInfo(BaseModel):
    version: str
    api_version: str | None = None
    os_type: Literal["linux", "windows"] | None = None
    compose: bool = False


class GpuInfo(BaseModel):
    vendor: str
    model: str
    memory_mb: int | None = None


class NodeResources(BaseModel):
    cpu_cores: int
    memory_mb: int
    disk_free_gb: dict[str, float] = Field(default_factory=dict)


class Hello(Payload):
    TYPE: ClassVar[str] = "hello"
    agent_version: str
    protocol_versions: list[int]
    node_id: str
    boot_id: str  # changes on every agent start
    hostname: str
    os: Literal["windows", "linux", "darwin"]
    os_version: str = ""
    arch: str = ""
    executors: list[Literal["process", "docker"]] = Field(default_factory=lambda: ["process"])
    docker: DockerInfo | None = None
    runtimes: dict[str, list[str]] = Field(default_factory=dict)  # {"python": ["3.12.7"], "node": [...]}
    resources: NodeResources | None = None
    gpus: list[GpuInfo] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
    observed_generation: int = 0  # last desired-state generation the agent applied


class Welcome(Payload):
    TYPE: ClassVar[str] = "welcome"
    protocol_version: int
    server_version: str
    node_id: str
    heartbeat_interval_s: float = 10.0
    metrics_interval_s: float = 15.0
    desired_generation: int = 0  # agent expects a desired_state if this is newer than its own


class Heartbeat(Payload):
    TYPE: ClassVar[str] = "heartbeat"
    uptime_s: float
    load1: float | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    components_total: int = 0
    components_healthy: int = 0
    outbox_size: int = 0


class Ack(Payload):
    TYPE: ClassVar[str] = "ack"
    ref_id: str
    ok: bool = True
    error: str | None = None


# ---------------------------------------------------------------- desired state


class SecretValue(BaseModel):
    """A secret delivered to the node. `value` is encrypted for the node from M8 on."""

    name: str
    version: int
    value: str


class DesiredComponent(BaseModel):
    key: str  # "<app>/<component>/<instance>"
    application: str
    release: int
    spec_hash: str
    desired: Literal["running", "stopped"] = "running"
    spec: ComponentSpec  # sources pinned (commit / digest / sha256)
    secrets: list[SecretValue] = Field(default_factory=list)

    @property
    def executor(self) -> str:
        return self.spec.executor


class AgentConfig(BaseModel):
    target_version: str | None = None
    metrics_interval_s: float = 15.0
    log_level: str = "INFO"


class DesiredState(Payload):
    TYPE: ClassVar[str] = "desired_state"
    RELIABLE: ClassVar[bool] = True
    node_id: str
    generation: int = Field(ge=0)
    components: list[DesiredComponent] = Field(default_factory=list)
    agent: AgentConfig = Field(default_factory=AgentConfig)


# ---------------------------------------------------------------- commands

CommandAction = Literal[
    "start", "stop", "restart", "kill", "reset",
    "run_train", "run_action", "exec",
    "collect_diagnostics", "restart_agent", "upgrade_agent",
]


class Command(Payload):
    TYPE: ClassVar[str] = "command"
    RELIABLE: ClassVar[bool] = True
    command_id: str  # idempotency key
    action: CommandAction
    target: str | None = None  # component key; None = the agent itself
    args: dict[str, Any] = Field(default_factory=dict)
    actor: str  # "user:alice", "ci:github", "system:rollout"
    timeout_s: float = Field(300.0, gt=0, le=24 * 3600)


class CommandResult(Payload):
    TYPE: ClassVar[str] = "command_result"
    RELIABLE: ClassVar[bool] = True
    command_id: str
    ok: bool
    exit_code: int | None = None
    output: str = ""  # truncated by the agent
    error: str | None = None
    duration_s: float = 0.0


# ---------------------------------------------------------------- reports


class ComponentReport(BaseModel):
    key: str
    release: int | None = None
    spec_hash: str | None = None
    state: str  # ServiceState value: STARTING, HEALTHY, ...
    message: str = ""
    pid: int | None = None
    container_id: str | None = None
    started_at: datetime | None = None
    restart_count: int = 0
    last_exit_code: int | None = None


class StatusReport(Payload):
    TYPE: ClassVar[str] = "status_report"
    RELIABLE: ClassVar[bool] = True
    observed_generation: int = 0
    management_mode: ManagementMode = "managed"
    components: list[ComponentReport] = Field(default_factory=list)
    reconciling: bool = False
    last_error: str | None = None
    # the agent's own /api/v1/status document (projects -> services with live state)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    system: dict[str, Any] = Field(default_factory=dict)


class Event(Payload):
    TYPE: ClassVar[str] = "event"
    RELIABLE: ClassVar[bool] = True
    event_id: str
    ts: datetime
    kind: str  # state, crash, train, deploy_step, ...
    severity: Severity = "info"
    component: str | None = None  # component key
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    actor: str | None = None


class Metrics(Payload):
    TYPE: ClassVar[str] = "metrics"
    ts: datetime
    node: dict[str, Any] = Field(default_factory=dict)
    agent: dict[str, Any] = Field(default_factory=dict)
    components: dict[str, dict[str, Any]] = Field(default_factory=dict)


# ---------------------------------------------------------------- node API proxy


class HttpRequest(Payload):
    """Central -> agent: run this request against the agent's own local REST API."""

    TYPE: ClassVar[str] = "http_request"
    request_id: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str  # relative to the agent's /api/v1/, e.g. "status" or "projects/demo/actions"
    query: str = ""  # raw query string, without "?"
    body: str | None = None
    content_type: str | None = None
    actor: str = "central"  # recorded in the agent's audit log
    timeout_s: float = Field(60.0, gt=0, le=3600)


class HttpResponse(Payload):
    TYPE: ClassVar[str] = "http_response"
    request_id: str
    status: int
    body: str = ""
    content_type: str | None = None


# ---------------------------------------------------------------- logs


class LogSubscribe(Payload):
    TYPE: ClassVar[str] = "log_subscribe"
    subscription_id: str
    component: str
    tail: int = Field(200, ge=0, le=10_000)
    follow: bool = True


class LogUnsubscribe(Payload):
    TYPE: ClassVar[str] = "log_unsubscribe"
    subscription_id: str


class LogLine(BaseModel):
    ts: datetime | None = None
    stream: Literal["stdout", "stderr", "usm"] = "stdout"
    text: str


class LogChunk(Payload):
    TYPE: ClassVar[str] = "log_chunk"
    subscription_id: str
    lines: list[LogLine]
    eof: bool = False


PAYLOAD_TYPES: dict[str, type[Payload]] = {
    cls.TYPE: cls
    for cls in (
        Hello, Welcome, Heartbeat, Ack, DesiredState, Command, CommandResult,
        StatusReport, Event, Metrics, LogSubscribe, LogUnsubscribe, LogChunk, HttpRequest, HttpResponse,
    )
}
