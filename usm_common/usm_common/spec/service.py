"""Local projects: what the node agent runs in standalone mode (the YAML users import today)."""

from typing import Literal

from pydantic import Field, model_validator

from usm_common.graph import CycleError, topo_layers
from usm_common.spec.base import Ident, Strict
from usm_common.spec.policies import DependsOn, LogPolicy, RestartPolicy, StopPolicy
from usm_common.spec.probes import HEALTH_PROBE_TYPES, Probe
from usm_common.spec.trains import TRAIN_STAGES, NamedActions, Trains


def check_command(owner: str, command: list[str] | str | None, shell: bool, required: bool = True) -> None:
    if command is None:
        if required:
            raise ValueError(f"{owner}: command is required")
        return
    if isinstance(command, str):
        if not shell:
            raise ValueError(f"{owner}: command must be a list of arguments (or set shell: true to use a shell string)")
        if not command.strip():
            raise ValueError(f"{owner}: command is empty")
    elif not command or not command[0].strip():
        raise ValueError(f"{owner}: command is empty")


def check_health_checks(owner: str, health_checks: list) -> None:
    for hc in health_checks:
        if hc.type not in HEALTH_PROBE_TYPES:
            raise ValueError(
                f"{owner}: health check type '{hc.type}' not allowed (use one of {sorted(HEALTH_PROBE_TYPES)})"
            )


def check_graph(graph: dict[str, list[str]], what: str = "service") -> None:
    known = set(graph)
    for node, deps in graph.items():
        for d in deps:
            if d == node:
                raise ValueError(f"{what} '{node}' depends on itself")
            if d not in known:
                raise ValueError(f"{what} '{node}' depends on unknown {what} '{d}'")
    try:
        topo_layers(graph)
    except CycleError as e:
        raise ValueError(str(e)) from e


def check_actions(owner: str, actions: dict) -> None:
    clash = sorted(set(actions) & set(TRAIN_STAGES))
    if clash:
        raise ValueError(f"{owner}: action names must not reuse train stage names: {', '.join(clash)}")


def check_unique(ids: list[str], what: str) -> None:
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate {what} ids: {', '.join(dupes)}")


class ServiceSpec(Strict):
    id: Ident
    name: str | None = None
    enabled: bool = True
    kind: Literal["long_running", "one_shot"] = "long_running"
    command: list[str] | str
    shell: bool = False
    cwd: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    env_file: str | None = None
    depends_on: list[DependsOn] = Field(default_factory=list)
    readiness: Probe | None = None
    health_checks: list[Probe] = Field(default_factory=list)
    start_period_s: float = Field(0.0, ge=0, le=3600)
    restart_policy: RestartPolicy = Field(default_factory=RestartPolicy)
    stop_policy: StopPolicy = Field(default_factory=StopPolicy)
    log_policy: LogPolicy = Field(default_factory=LogPolicy)
    trains: Trains = Field(default_factory=Trains)  # commands run at lifecycle points (pre_start, ...)
    actions: NamedActions = Field(default_factory=dict)  # named commands operators can run on demand

    @model_validator(mode="after")
    def check_service(self) -> "ServiceSpec":
        owner = f"service '{self.id}'"
        check_command(owner, self.command, self.shell)
        check_health_checks(owner, self.health_checks)
        check_actions(owner, self.actions)
        if any(d.id == self.id for d in self.depends_on):
            raise ValueError(f"service '{self.id}' depends on itself")
        return self

    @property
    def display_name(self) -> str:
        return self.name or self.id


class ProjectSpec(Strict):
    id: Ident
    name: str | None = None
    description: str = ""
    autostart: bool = False  # start on machine boot
    cwd: str | None = None  # base dir for relative service cwd
    env: dict[str, str] = Field(default_factory=dict)
    env_file: str | None = None
    services: list[ServiceSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_project(self) -> "ProjectSpec":
        check_unique([s.id for s in self.services], "service")
        check_graph(self.graph())
        return self

    def graph(self) -> dict[str, list[str]]:
        return {s.id: [d.id for d in s.depends_on] for s in self.services}

    def service(self, service_id: str) -> ServiceSpec | None:
        return next((s for s in self.services if s.id == service_id), None)

    @property
    def display_name(self) -> str:
        return self.name or self.id
