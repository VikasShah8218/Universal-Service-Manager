"""Dependency, restart, stop and log policies."""

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from usm_common.spec.base import Ident, Strict


class DependsOn(Strict):
    id: Ident
    condition: Literal["started", "healthy", "completed"] = "healthy"

    @model_validator(mode="before")
    @classmethod
    def shorthand(cls, v: Any) -> Any:
        # allow `depends_on: [central-manager]`
        if isinstance(v, str):
            return {"id": v}
        return v


class RestartPolicy(Strict):
    mode: Literal["never", "on_failure", "always"] = "on_failure"
    max: int = Field(5, ge=0, le=10_000)  # attempts within window_s; 0 = unlimited
    window_s: float = Field(600.0, gt=0)
    backoff: list[float] = Field(default_factory=lambda: [1, 2, 5, 15, 30], min_length=1)

    @field_validator("backoff")
    @classmethod
    def non_negative(cls, v: list[float]) -> list[float]:
        if any(x < 0 for x in v):
            raise ValueError("backoff values must be >= 0")
        return v


class StopPolicy(Strict):
    graceful: bool = True  # Ctrl+C (Windows) / SIGTERM (POSIX) first
    timeout_s: float = Field(10.0, ge=0, le=600)


class LogPolicy(Strict):
    max_bytes: int = Field(10 * 1024 * 1024, ge=64 * 1024)
    max_files: int = Field(5, ge=1, le=100)
    buffer_lines: int = Field(2000, ge=100, le=100_000)
