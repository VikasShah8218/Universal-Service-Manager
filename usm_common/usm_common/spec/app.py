"""Applications (`usm.app.yaml`): what the Central Manager deploys onto nodes.

An application has components; each component is one supervised unit, either a
native process (git / bundle / directory / archive source) or a container
(docker_image / dockerfile / compose source).
"""

import copy
from typing import Any, Literal

from pydantic import Field, model_validator

from usm_common.spec.base import Ident, Strict
from usm_common.spec.placement import Placement
from usm_common.spec.policies import DependsOn, LogPolicy, RestartPolicy, StopPolicy
from usm_common.spec.probes import Probe
from usm_common.spec.runtime import AutoRuntime, Runtime
from usm_common.spec.service import check_actions, check_command, check_graph, check_health_checks, check_unique
from usm_common.spec.sources import CONTAINER_SOURCES, Source
from usm_common.spec.trains import NamedActions, Trains

API_VERSION = "usm/v3"


class PortSpec(Strict):
    name: Ident | None = None
    port: int = Field(ge=1, le=65535)  # port the service listens on
    publish: int | None = Field(None, ge=1, le=65535)  # containers: host port
    protocol: Literal["tcp", "udp"] = "tcp"
    host_ip: str | None = None


class FileSpec(Strict):
    """A file written next to the service (native: relative to its cwd; container: absolute path inside)."""

    path: str
    content: str | None = None  # inline text; may contain ${secret:...} and {{ ... }} templates
    from_: str | None = Field(None, alias="from")  # file shipped with the release
    template: bool = False  # render {{ ... }} with Jinja-like templating
    mode: str | None = Field(None, pattern=r"^0?[0-7]{3}$")

    model_config = Strict.model_config | {"populate_by_name": True}

    @model_validator(mode="after")
    def one_source(self) -> "FileSpec":
        if (self.content is None) == (self.from_ is None):
            raise ValueError(f"file '{self.path}': set exactly one of content / from")
        return self


class VolumeSpec(Strict):
    target: str  # path inside the container
    name: Ident | None = None  # named volume (kept across releases)
    host_path: str | None = None
    read_only: bool = False

    @model_validator(mode="after")
    def one_kind(self) -> "VolumeSpec":
        if (self.name is None) == (self.host_path is None):
            raise ValueError(f"volume '{self.target}': set exactly one of name / host_path")
        return self


class Resources(Strict):
    cpus: float | None = Field(None, gt=0, le=1024)
    memory_mb: int | None = Field(None, ge=4)
    gpus: Literal["all"] | int | None = None


class ComponentSpec(Strict):
    id: Ident
    name: str | None = None
    enabled: bool = True
    kind: Literal["long_running", "one_shot"] = "long_running"
    source: Source
    runtime: Runtime = Field(default_factory=AutoRuntime)
    # native: required unless the runtime can infer it; containers: optional override of the image CMD
    command: list[str] | str | None = None
    entrypoint: list[str] | None = None  # containers only
    shell: bool = False
    cwd: str | None = None  # native: relative to the source root
    env: dict[str, str] = Field(default_factory=dict)
    env_files: list[str] = Field(default_factory=list)
    files: list[FileSpec] = Field(default_factory=list)
    volumes: list[VolumeSpec] = Field(default_factory=list)
    ports: list[PortSpec] = Field(default_factory=list)
    network: Literal["bridge", "host"] = "bridge"
    resources: Resources | None = None
    trains: Trains = Field(default_factory=Trains)
    actions: NamedActions = Field(default_factory=dict)
    depends_on: list[DependsOn] = Field(default_factory=list)
    readiness: Probe | None = None
    health_checks: list[Probe] = Field(default_factory=list)
    start_period_s: float = Field(0.0, ge=0, le=3600)
    restart_policy: RestartPolicy = Field(default_factory=RestartPolicy)
    stop_policy: StopPolicy = Field(default_factory=StopPolicy)
    log_policy: LogPolicy = Field(default_factory=LogPolicy)
    placement: Placement = Field(default_factory=Placement)

    @property
    def executor(self) -> Literal["process", "docker"]:
        return "docker" if self.source.type in CONTAINER_SOURCES else "process"

    @property
    def display_name(self) -> str:
        return self.name or self.id

    @model_validator(mode="after")
    def check_component(self) -> "ComponentSpec":
        owner = f"component '{self.id}'"
        check_command(owner, self.command, self.shell, required=False)
        check_health_checks(owner, self.health_checks)
        check_actions(owner, self.actions)
        if self.executor == "docker":
            if self.runtime.type != "auto":
                raise ValueError(f"{owner}: 'runtime' is for native components, not containers")
            if self.cwd is not None:
                raise ValueError(f"{owner}: 'cwd' is for native components (containers use the image WORKDIR)")
        else:
            for name, value in (("volumes", self.volumes), ("entrypoint", self.entrypoint),
                                ("resources", self.resources)):
                if value:
                    raise ValueError(f"{owner}: '{name}' is only supported for containers")
            if any(p.publish for p in self.ports):
                raise ValueError(f"{owner}: 'publish' is only for containers (native services bind their own port)")
            if self.network != "bridge":
                raise ValueError(f"{owner}: 'network' is only supported for containers")
        if self.source.type == "compose" and (self.command or self.files or self.volumes or self.ports):
            raise ValueError(f"{owner}: compose components take their settings from the compose files")
        return self


class AppDefaults(Strict):
    env: dict[str, str] = Field(default_factory=dict)
    restart_policy: RestartPolicy | None = None
    stop_policy: StopPolicy | None = None
    log_policy: LogPolicy | None = None
    placement: Placement | None = None


class AppSpec(Strict):
    api_version: Literal["usm/v3"] = Field(API_VERSION, alias="apiVersion")
    application: Ident
    description: str = ""
    defaults: AppDefaults = Field(default_factory=AppDefaults)
    components: list[ComponentSpec] = Field(min_length=1)

    model_config = Strict.model_config | {"populate_by_name": True}

    @model_validator(mode="before")
    @classmethod
    def apply_defaults(cls, data: Any) -> Any:
        """Defaults are merged into each component before validation (component values win)."""
        if not isinstance(data, dict) or not isinstance(data.get("defaults"), dict):
            return data
        defaults = data["defaults"]
        components = []
        for comp in data.get("components") or []:
            if not isinstance(comp, dict):
                components.append(comp)
                continue
            comp = copy.deepcopy(comp)
            if defaults.get("env"):
                comp["env"] = {**defaults["env"], **(comp.get("env") or {})}
            for key in ("restart_policy", "stop_policy", "log_policy", "placement"):
                if defaults.get(key) is not None and key not in comp:
                    comp[key] = copy.deepcopy(defaults[key])
            components.append(comp)
        return {**data, "components": components}

    @model_validator(mode="after")
    def check_app(self) -> "AppSpec":
        check_unique([c.id for c in self.components], "component")
        check_graph(self.graph(), what="component")
        return self

    def graph(self) -> dict[str, list[str]]:
        return {c.id: [d.id for d in c.depends_on] for c in self.components}

    def component(self, component_id: str) -> ComponentSpec | None:
        return next((c for c in self.components if c.id == component_id), None)
