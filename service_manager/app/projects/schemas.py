"""Project / service configuration.

ProjectSpec is the single validated shape of a project's config: the API
(JSON), YAML import/export and the database all go through it. The models live
in usm_common.spec (shared with the Central Manager) and are re-exported here.
"""

from pydantic import BaseModel

from usm_common.spec import (
    HEALTH_PROBE_TYPES,
    ID_PATTERN,
    DelayProbe,
    DependsOn,
    HttpProbe,
    Ident,
    LogPolicy,
    LogRegexProbe,
    Probe,
    ProcessProbe,
    ProjectSpec,
    RestartPolicy,
    ServiceSpec,
    StopPolicy,
    TcpProbe,
)

__all__ = [
    "HEALTH_PROBE_TYPES", "ID_PATTERN", "ApplyResultOut", "DelayProbe", "DependsOn", "HttpProbe", "Ident",
    "LogPolicy", "LogRegexProbe", "Probe", "ProcessProbe", "ProjectSpec", "RestartPolicy", "ServiceSpec",
    "StopPolicy", "TcpProbe",
]


class ApplyResultOut(BaseModel):
    created: bool
    added: list[str] = []
    removed: list[str] = []
    changed: list[str] = []  # config changed (running ones keep the old config until restarted)
    restarted: list[str] = []
