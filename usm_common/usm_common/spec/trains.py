"""Command trains: ordered commands bound to lifecycle stages.

    trains:
      install:   [["python", "-m", "aerich", "upgrade"]]        # once per release
      pre_start:                                                 # before EVERY start, incl. crash restarts
        - run: ["python", "scripts/check_db.py"]
          timeout_s: 60
          retries: 3
        - run: "del /q tmp\\*.lock"
          shell: true
          continue_on_error: true
"""

from typing import Any, Literal

from pydantic import Field, model_validator

from usm_common.spec.base import Ident, Strict

TrainStage = Literal["install", "pre_start", "post_start", "pre_stop", "post_stop", "on_failure"]
TRAIN_STAGES: tuple[str, ...] = ("install", "pre_start", "post_start", "pre_stop", "post_stop", "on_failure")
StartReason = Literal["deploy", "manual", "restart", "crash", "boot"]
START_REASONS: tuple[str, ...] = ("deploy", "manual", "restart", "crash", "boot")

DEFAULT_TIMEOUTS = {"install": 300.0}
DEFAULT_TIMEOUT = 60.0


class TrainStep(Strict):
    run: list[str] | str
    name: str | None = None
    shell: bool = False
    cwd: str | None = None  # relative to the service cwd
    env: dict[str, str] = Field(default_factory=dict)
    timeout_s: float | None = Field(None, gt=0, le=24 * 3600)  # None = stage default
    retries: int = Field(0, ge=0, le=100)
    retry_delay_s: float = Field(2.0, ge=0, le=3600)
    continue_on_error: bool = False
    # pre_start only: which kinds of start run this step (default: all)
    run_on: list[StartReason] | None = None

    @model_validator(mode="before")
    @classmethod
    def shorthand(cls, v: Any) -> Any:
        # allow a bare argv list:  - ["python", "manage.py", "check"]
        if isinstance(v, list):
            return {"run": v}
        return v

    @model_validator(mode="after")
    def check_step(self) -> "TrainStep":
        if isinstance(self.run, str):
            if not self.shell:
                raise ValueError("train step: a string command needs shell: true (or use an argument list)")
            if not self.run.strip():
                raise ValueError("train step: command is empty")
        elif not self.run or not self.run[0].strip():
            raise ValueError("train step: command is empty")
        return self

    @property
    def display(self) -> str:
        if self.name:
            return self.name
        return self.run if isinstance(self.run, str) else " ".join(self.run)

    def applies_to(self, reason: str) -> bool:
        return self.run_on is None or reason in self.run_on


class Trains(Strict):
    install: list[TrainStep] = Field(default_factory=list)
    pre_start: list[TrainStep] = Field(default_factory=list)
    post_start: list[TrainStep] = Field(default_factory=list)
    pre_stop: list[TrainStep] = Field(default_factory=list)
    post_stop: list[TrainStep] = Field(default_factory=list)
    on_failure: list[TrainStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def run_on_only_for_pre_start(self) -> "Trains":
        for stage in TRAIN_STAGES:
            if stage != "pre_start" and any(s.run_on is not None for s in getattr(self, stage)):
                raise ValueError(f"trains.{stage}: run_on is only supported for pre_start")
        return self

    def stage(self, name: str) -> list[TrainStep]:
        if name not in TRAIN_STAGES:
            raise ValueError(f"unknown train stage {name!r}")
        return getattr(self, name)

    def is_empty(self) -> bool:
        return not any(getattr(self, s) for s in TRAIN_STAGES)


NamedActions = dict[Ident, list[TrainStep]]


def stage_timeout(stage: str, step: TrainStep) -> float:
    return step.timeout_s or DEFAULT_TIMEOUTS.get(stage, DEFAULT_TIMEOUT)
