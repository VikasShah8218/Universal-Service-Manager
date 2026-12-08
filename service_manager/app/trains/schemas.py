from datetime import datetime

from pydantic import BaseModel


class StepResultOut(BaseModel):
    step: int
    command: str
    ok: bool
    exit_code: int | None
    error: str | None
    attempts: int
    duration_s: float
    skipped: bool


class TrainResultOut(BaseModel):
    name: str
    reason: str
    ok: bool
    stopped: bool
    error: str | None
    steps: list[StepResultOut]


class TrainRunOut(BaseModel):
    id: int
    name: str
    reason: str
    step: int
    steps: int
    command: str
    attempt: int
    ok: bool
    exit_code: int | None
    error: str | None
    started_at: datetime
    duration_s: float
