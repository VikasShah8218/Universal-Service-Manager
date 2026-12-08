"""Command trains: real processes, real restarts."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from conftest import fixture_cmd, free_port, pid_alive, project, svc, wait_until

PY = sys.executable


def mark(path: Path, text: str = "${USM_START_REASON}") -> list[str]:
    """A step that appends a line to `path` (the start reason by default)."""
    code = (
        "import os,sys;"
        f"t=os.path.expandvars({text!r});"
        f"open({str(path)!r},'a').write(t+chr(10));"
        "print('marked', t)"
    )
    return [PY, "-c", code]


def py(code: str) -> list[str]:
    return [PY, "-c", code]


def lines(path: Path) -> list[str]:
    return path.read_text().split() if path.exists() else []


def state(engine, p="p", s="s"):
    return engine.get_service(p, s).state.value


def web(port: int, **kw) -> dict:
    return svc("s", fixture_cmd("sleeper.py", "--port", str(port)),
               readiness={"type": "tcp", "port": port, "timeout_s": 10}, **kw)


async def start(engine, spec):
    await engine.create_project(spec, "test")
    await engine.project_action("p", "start", None, "test")


# ---------------------------------------------------------------- pre_start


async def test_pre_start_runs_before_every_start(engine, tmp_path):
    marks = tmp_path / "marks.txt"
    port = free_port()
    await start(engine, project("p", [web(port, trains={"pre_start": [mark(marks)]})], tmp_path))
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY")
    assert lines(marks) == ["manual"]

    await engine.service_action("p", "s", "restart", "test")
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY after restart")
    assert lines(marks) == ["manual", "restart"]

    pid = engine.get_service("p", "s").handle.pid
    await engine.service_action("p", "s", "kill", "test")  # crash -> restart policy
    await wait_until(lambda: len(lines(marks)) == 3, msg="pre_start after crash")
    await wait_until(lambda: state(engine) == "HEALTHY" and engine.get_service("p", "s").handle.pid != pid,
                     msg="HEALTHY after crash")
    assert lines(marks) == ["manual", "restart", "crash"]

    sup = engine.get_service("p", "s")
    assert any("[usm] train pre_start step 1/1" in line.text for line in sup.logs.tail(200))
    assert any("marked crash" in line.text for line in sup.logs.tail(200))


async def test_pre_start_failure_prevents_spawn_and_fails(engine, tmp_path):
    marks = tmp_path / "ran.txt"
    spec = project("p", [svc("s", mark(marks, "service-ran"),
                             trains={"pre_start": [py("import sys; sys.exit(3)")]},
                             restart_policy={"max": 2, "window_s": 60, "backoff": [0.1]})], tmp_path)
    await start(engine, spec)
    await wait_until(lambda: state(engine) == "FAILED", msg="FAILED")
    sup = engine.get_service("p", "s")
    assert not marks.exists(), "the service itself must never start"
    assert "train pre_start step 1" in sup.last_error and "exit code 3" in sup.last_error
    assert sup.restart_count == 2


async def test_run_on_skips_steps(engine, tmp_path):
    marks = tmp_path / "marks.txt"
    spec = project("p", [svc("s", fixture_cmd("crasher.py", "--after", "0.3", "--code", "1"),
                             trains={"pre_start": [{"run": mark(marks), "run_on": ["manual"]}]},
                             restart_policy={"max": 2, "window_s": 60, "backoff": [0.1]})], tmp_path)
    await start(engine, spec)
    await wait_until(lambda: state(engine) == "FAILED", msg="FAILED")
    assert lines(marks) == ["manual"]  # not on the two crash restarts


async def test_timeout_retries_and_continue_on_error(engine, tmp_path):
    counter = tmp_path / "n.txt"
    flaky = py(f"import pathlib,sys; p=pathlib.Path({str(counter)!r}); n=int(p.read_text() if p.exists() else 0)+1;"
               "p.write_text(str(n)); sys.exit(0 if n >= 2 else 1)")
    port = free_port()
    trains = {"pre_start": [
        {"run": py("import time; time.sleep(30)"), "timeout_s": 0.5, "continue_on_error": True},
        {"run": flaky, "retries": 2, "retry_delay_s": 0.1},
    ]}
    t0 = time.monotonic()
    await start(engine, project("p", [web(port, trains=trains)], tmp_path))
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY")
    assert time.monotonic() - t0 < 20
    assert counter.read_text() == "2"

    from app.trains.models import TrainRun
    runs = await TrainRun.filter(project_id="p", service_id="s").order_by("id")
    assert [(r.step, r.attempt, r.ok) for r in runs] == [(1, 1, False), (2, 1, False), (2, 2, True)]
    assert "timed out" in runs[0].error


async def test_unresolvable_step_is_not_retried(engine, tmp_path):
    spec = project("p", [svc("s", fixture_cmd("sleeper.py"),
                             trains={"pre_start": [{"run": ["no-such-tool-xyz"], "retries": 5}]},
                             restart_policy={"mode": "never"})], tmp_path)
    await start(engine, spec)
    await wait_until(lambda: state(engine) == "FAILED", msg="FAILED")
    assert "executable not found" in engine.get_service("p", "s").last_error


async def test_stop_interrupts_a_long_pre_start(engine, tmp_path):
    pidfile = tmp_path / "step.pid"
    step = py(f"import os,time; open({str(pidfile)!r},'w').write(str(os.getpid())); time.sleep(60)")
    await start(engine, project("p", [svc("s", fixture_cmd("sleeper.py"), trains={"pre_start": [step]})], tmp_path))
    await wait_until(lambda: pidfile.exists() and pidfile.read_text(), msg="step running")
    assert state(engine) == "PREPARING"
    t0 = time.monotonic()
    await engine.service_action("p", "s", "stop", "test")
    assert time.monotonic() - t0 < 8
    assert state(engine) == "STOPPED"
    assert not pid_alive(int(pidfile.read_text()))


# ---------------------------------------------------------------- other stages


async def test_install_runs_once_per_change(engine, tmp_path):
    marks = tmp_path / "install.txt"
    port = free_port()
    await start(engine, project("p", [web(port, trains={"install": [mark(marks, "v1")]})], tmp_path))
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY")
    await engine.service_action("p", "s", "restart", "test")
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY again")
    assert lines(marks) == ["v1"]  # not again on restart

    await engine.update_project(project("p", [web(port, trains={"install": [mark(marks, "v2")]})], tmp_path),
                                "test", restart_changed=True)
    await wait_until(lambda: lines(marks) == ["v1", "v2"], msg="install after change")


async def test_post_start_pre_stop_post_stop(engine, tmp_path):
    marks = tmp_path / "marks.txt"
    port = free_port()
    trains = {"post_start": [mark(marks, "post_start")], "pre_stop": [mark(marks, "pre_stop")],
              "post_stop": [mark(marks, "post_stop")]}
    await start(engine, project("p", [web(port, trains=trains)], tmp_path))
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY")
    assert lines(marks) == ["post_start"]
    await engine.service_action("p", "s", "stop", "test")
    assert lines(marks) == ["post_start", "pre_stop", "post_stop"]


async def test_post_start_failure_counts_as_failed_start(engine, tmp_path):
    port = free_port()
    spec = project("p", [web(port, trains={"post_start": [py("import sys; sys.exit(9)")]},
                             restart_policy={"max": 1, "window_s": 60, "backoff": [0.1]})], tmp_path)
    await start(engine, spec)
    await wait_until(lambda: state(engine) == "FAILED", msg="FAILED")
    assert "post_start" in engine.get_service("p", "s").last_error


async def test_on_failure_runs_when_giving_up(engine, tmp_path):
    marks = tmp_path / "marks.txt"
    spec = project("p", [svc("s", fixture_cmd("crasher.py", "--after", "0.1", "--code", "2"),
                             trains={"on_failure": [mark(marks, "gave-up")]},
                             restart_policy={"max": 1, "window_s": 60, "backoff": [0.1]})], tmp_path)
    await start(engine, spec)
    await wait_until(lambda: lines(marks) == ["gave-up"], msg="on_failure ran")
    assert state(engine) == "FAILED"


# ---------------------------------------------------------------- on demand


async def test_run_named_action_and_stage(engine, tmp_path):
    marks = tmp_path / "marks.txt"
    spec = project("p", [svc("s", fixture_cmd("sleeper.py"), actions={"clear-cache": [mark(marks, "cleared")]},
                             trains={"install": [mark(marks, "installed")]})], tmp_path)
    await engine.create_project(spec, "test")

    res = await engine.run_train("p", "s", "clear-cache", "test")
    assert res["ok"] and res["steps"][0]["exit_code"] == 0
    res = await engine.run_train("p", "s", "install", "test")
    assert res["ok"]
    assert lines(marks) == ["cleared", "installed"]

    # a manual install counts: the next start does not repeat it
    await engine.project_action("p", "start", None, "test")
    await wait_until(lambda: state(engine) == "HEALTHY", msg="HEALTHY")
    assert lines(marks) == ["cleared", "installed"]


async def test_train_api(tmp_path):
    from fastapi.testclient import TestClient

    from main import app
    from settings.settings import settings
    from utilities.security import set_token

    marks = tmp_path / "marks.txt"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = settings.read_or_create_token()
        set_token(token)
        h = {"Authorization": f"Bearer {token}"}
        spec = project("api", [svc("s", fixture_cmd("sleeper.py"),
                                   actions={"hello": [mark(marks, "hi")], "boom": [py("raise SystemExit(4)")]})],
                       tmp_path)
        assert client.post("/api/v1/projects", json=spec.model_dump(mode="json"), headers=h).status_code in (200, 201)

        r = client.post("/api/v1/projects/api/services/s/trains/hello/run", headers=h)
        assert r.status_code == 200 and r.json()["ok"], r.text
        r = client.post("/api/v1/projects/api/services/s/trains/boom/run", headers=h)
        assert r.status_code == 200 and not r.json()["ok"] and "exit code 4" in r.json()["error"]
        assert client.post("/api/v1/projects/api/services/s/trains/nope/run", headers=h).status_code == 404

        runs = client.get("/api/v1/projects/api/services/s/trains/runs", headers=h).json()
        assert [r["name"] for r in runs] == ["boom", "hello"]
        assert lines(marks) == ["hi"]
        client.delete("/api/v1/projects/api", headers=h)
