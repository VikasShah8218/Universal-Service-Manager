"""Readiness and health probes."""

import re
from typing import Annotated, Literal, Union

from pydantic import Field, field_validator

from usm_common.spec.base import Strict


class _ProbeCommon(Strict):
    # readiness: total time to wait for the probe to pass
    timeout_s: float = Field(60.0, gt=0, le=3600)
    # health checks: how often, how many consecutive failures before "unhealthy"
    interval_s: float = Field(10.0, ge=0.2, le=3600)
    failures: int = Field(3, ge=1, le=100)
    # a single probe attempt
    attempt_timeout_s: float = Field(3.0, gt=0, le=120)


class TcpProbe(_ProbeCommon):
    type: Literal["tcp"]
    host: str = "127.0.0.1"
    port: int = Field(ge=1, le=65535)


class HttpProbe(_ProbeCommon):
    type: Literal["http"]
    url: str
    expect_status: list[int] | None = None  # None -> any 2xx/3xx

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return v


class LogRegexProbe(_ProbeCommon):
    type: Literal["log_regex"]
    pattern: str

    @field_validator("pattern")
    @classmethod
    def check_pattern(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:
            raise ValueError(f"invalid regex: {e}") from e
        return v


class DelayProbe(_ProbeCommon):
    type: Literal["delay"]
    seconds: float = Field(ge=0, le=3600)


class ProcessProbe(_ProbeCommon):
    type: Literal["process"]


Probe = Annotated[
    Union[TcpProbe, HttpProbe, LogRegexProbe, DelayProbe, ProcessProbe],
    Field(discriminator="type"),
]
HEALTH_PROBE_TYPES = {"tcp", "http", "process"}
