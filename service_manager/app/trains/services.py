"""Command trains: run a service's ordered commands at lifecycle points or on demand.

Each step is launched exactly like the service itself (same cwd, env, env files,
PATH lookup, .cmd shim on Windows) in its own contained process tree, and its
output is appended to the service log between `=== [usm] train ... ===` markers,
so it shows up in `usm logs` and the UI next to the service's own output.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.processes import Platform, SpawnSpec
from app.processes.launch import ResolveError, build_launch
from usm_common.spec import ProjectSpec, ServiceSpec, TrainStep, stage_timeout
from utilities.common import race

logger = logging.getLogger("usm.trains")

KEEP_RUNS_PER_SERVICE = 200


@dataclass
class StepResult:
    step: int
    command: str
    ok: bool
    exit_code: int | None = None
    error: str | None = None
    attempts: int = 1
    duration_s: float = 0.0
    skipped: bool = False


@dataclass
class TrainResult:
    name: str
    reason: str
    ok: bool = True
    stopped: bool = False  # interrupted by a stop request
    steps: list[StepResult] = field(default_factory=list)

    @property
    def error(self) -> str | None:
        failed = next((s for s in self.steps if not s.ok and not s.skipped), None)
        if self.stopped:
            return f"train {self.name} interrupted by stop"
        if failed is None:
            return None
        return f"train {self.name} step {failed.step} ({failed.command}) failed: {failed.error}"

    def as_dict(self) -> dict:
        return {**asdict(self), "error": self.error}


class TrainRunner:
    """Runs one train (an ordered list of steps) for one service."""

    def __init__(
        self,
        *,
        project: ProjectSpec,
        service: ServiceSpec,
        platform: Platform,
        log_path: Path,
        write_marker: Callable[[str], None],
        on_event: Callable[..., None] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ):
        self.project = project
        self.service = service
        self.platform = platform
        self.log_path = log_path
        self.write_marker = write_marker
        self.on_event = on_event or (lambda *a, **k: None)
        self.on_progress = on_progress or (lambda msg: None)

    async def run(self, name: str, steps: list[TrainStep], reason: str,
                  stop_event: asyncio.Event | None = None, timeout_stage: str | None = None) -> TrainResult:
        """Run `steps` in order. Stops at the first failing step (unless it has continue_on_error)."""
        stop_event = stop_event or asyncio.Event()
        result = TrainResult(name=name, reason=reason)
        todo = [s for s in steps if s.applies_to(reason)]
        for i, step in enumerate(steps, start=1):
            if step not in todo:
                result.steps.append(StepResult(i, step.display, ok=True, skipped=True))
                continue
            if stop_event.is_set():
                result.ok, result.stopped = False, True
                break
            self.on_progress(f"{name} {i}/{len(steps)}: {step.display}")
            res = await self._run_step(name, i, len(steps), step, reason, stop_event, timeout_stage or name)
            result.steps.append(res)
            if res.error == "stopped":
                result.ok, result.stopped = False, True
                break
            if not res.ok and not step.continue_on_error:
                result.ok = False
                break
        level = "info" if result.ok else "warning"
        msg = f"train {name} ({reason}) " + ("ok" if result.ok else (result.error or "failed"))
        self.on_event("train", msg, level=level, train=name, reason=reason, ok=result.ok,
                      steps=[asdict(s) for s in result.steps])
        return result

    # ------------------------------------------------------------------ one step

    async def _run_step(self, name: str, index: int, total: int, step: TrainStep, reason: str,
                        stop_event: asyncio.Event, timeout_stage: str) -> StepResult:
        timeout = stage_timeout(timeout_stage, step)
        attempts = step.retries + 1
        started = time.monotonic()
        res = StepResult(index, step.display, ok=False)
        for attempt in range(1, attempts + 1):
            res.attempts = attempt
            started_at = datetime.now(UTC)
            t0 = time.monotonic()
            ok, code, error, retryable = await self._attempt(name, index, total, step, reason, timeout,
                                                             stop_event, attempt)
            res.ok, res.exit_code, res.error = ok, code, error
            await self._record(name, reason, index, total, step, attempt, ok, code, error, started_at,
                               time.monotonic() - t0)
            if ok or not retryable or attempt == attempts:
                break
            self.write_marker(f"train {name} step {index}/{total} retry in {step.retry_delay_s:g}s")
            try:
                await asyncio.wait_for(stop_event.wait(), step.retry_delay_s)
                res.error = "stopped"
                break
            except TimeoutError:
                pass
        res.duration_s = round(time.monotonic() - started, 3)
        return res

    def _plan(self, step: TrainStep, name: str, reason: str):
        cwd = self.service.cwd
        if step.cwd:
            cwd = os.path.join(self.service.cwd or "", step.cwd) if not os.path.isabs(step.cwd) else step.cwd
        env = {**self.service.env, **step.env, "USM_TRAIN": name, "USM_START_REASON": reason}
        derived = self.service.model_copy(update={"command": step.run, "shell": step.shell, "cwd": cwd, "env": env})
        return build_launch(self.project, derived)

    async def _attempt(self, name: str, index: int, total: int, step: TrainStep, reason: str, timeout: float,
                       stop_event: asyncio.Event, attempt: int) -> tuple[bool, int | None, str | None, bool]:
        """-> (ok, exit_code, error, retryable)"""
        label = f"train {name} step {index}/{total}" + (f" (attempt {attempt})" if attempt > 1 else "")
        try:
            plan = self._plan(step, name, reason)
        except (ResolveError, OSError) as e:
            self.write_marker(f"{label} FAILED: {e}")
            return False, None, str(e), False
        self.write_marker(f"{label}: {plan.display}")
        tag = f"{self.project.id}-{self.service.id}-{name}"
        try:
            handle = self.platform.spawn(SpawnSpec(argv=plan.argv, cwd=plan.cwd, env=plan.env,
                                                   log_path=self.log_path, tag=tag))
        except OSError as e:
            self.write_marker(f"{label} FAILED to start: {e}")
            return False, None, f"failed to start: {e}", False

        t0 = time.monotonic()
        winner, code = await race(exit=handle.wait(), stop=stop_event.wait(), timeout=asyncio.sleep(timeout))
        if winner != "exit":
            await asyncio.to_thread(handle.kill_tree)
            try:
                await asyncio.wait_for(handle.wait(), 5)
            except TimeoutError:
                logger.warning("[%s/%s] train step pid %s survived kill", self.project.id, self.service.id, handle.pid)
            if winner == "stop":
                self.write_marker(f"{label} interrupted by stop")
                return False, None, "stopped", False
            self.write_marker(f"{label} TIMED OUT after {timeout:g}s")
            return False, None, f"timed out after {timeout:g}s", True
        await asyncio.to_thread(handle.kill_tree)  # leftovers a step started in the background
        took = time.monotonic() - t0
        if code == 0:
            self.write_marker(f"{label} ok ({took:.1f}s)")
            return True, 0, None, False
        self.write_marker(f"{label} FAILED with exit code {code} ({took:.1f}s)")
        return False, code, f"exit code {code}", True

    async def _record(self, name: str, reason: str, index: int, total: int, step: TrainStep, attempt: int,
                      ok: bool, code: int | None, error: str | None, started_at: datetime, duration: float) -> None:
        from app.trains.models import TrainRun

        try:
            await TrainRun.create(
                project_id=self.project.id, service_id=self.service.id, name=name, reason=reason,
                step=index, steps=total, command=step.display[:4000], attempt=attempt, ok=ok,
                exit_code=code, error=error, started_at=started_at, duration_s=round(duration, 3),
            )
            old = await (TrainRun.filter(project_id=self.project.id, service_id=self.service.id)
                         .order_by("-id").offset(KEEP_RUNS_PER_SERVICE).values_list("id", flat=True))
            if old:
                await TrainRun.filter(id__in=list(old)).delete()
        except Exception as e:  # history is nice to have; never fail a start because of it
            logger.debug("could not record train run: %s", e)
