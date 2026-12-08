"""End to end: a real Central Manager process + this agent, linked over a real WebSocket.

central (subprocess, random port)  <--ws--  agent (this app, TestClient)
The test drives the agent ONLY through central's API, like a remote user would.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from conftest import fixture_cmd, free_port, svc

CENTRAL_DIR = Path(__file__).resolve().parents[2] / "control_plane"
ADMIN_PW = "e2e-admin-password"


def wait_for(pred, timeout=20.0, msg="condition"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = pred()
            if last:
                return last
        except httpx.HTTPError as e:
            last = e
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {msg} (last: {last!r})")


class CentralProcess:
    def __init__(self, tmp_path: Path):
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.tmp = tmp_path
        self.proc: subprocess.Popen | None = None
        self.client: httpx.Client | None = None

    def start(self) -> None:
        env = {**os.environ, "PORT": str(self.port), "HOST": "127.0.0.1", "DATA_DIR": str(self.tmp / "central"),
               "ADMIN_PASSWORD": ADMIN_PW, "LOG_LEVEL": "WARNING"}
        env.pop("DATABASE_URL", None)
        log = open(self.tmp / "central.log", "ab")
        self.proc = subprocess.Popen([sys.executable, "main.py"], cwd=CENTRAL_DIR, env=env, stdout=log,
                                     stderr=subprocess.STDOUT)
        log.close()
        wait_for(lambda: httpx.get(f"{self.base}/api/v1/health", timeout=1).status_code == 200, msg="central up")
        token = httpx.post(f"{self.base}/api/v1/auth/login", json={"username": "admin", "password": ADMIN_PW}).json()
        if self.client:
            self.client.close()
        self.client = httpx.Client(base_url=self.base, headers={"Authorization": f"Bearer {token['token']}"},
                                   timeout=30)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(10)


@pytest.fixture
def central_proc(tmp_path):
    if not (CENTRAL_DIR / "main.py").is_file():
        pytest.skip("control_plane not present")
    c = CentralProcess(tmp_path)
    c.start()
    try:
        yield c
    finally:
        c.stop()
        if c.client:
            c.client.close()


@pytest.fixture
def central(central_proc):
    return central_proc.base, central_proc.client


def test_agent_enrolls_and_is_controlled_through_central(central, tmp_path):
    from fastapi.testclient import TestClient

    from main import app
    from settings.settings import settings
    from utilities.security import set_token

    base, cm = central
    with TestClient(app, base_url="http://127.0.0.1") as agent:
        token = settings.read_or_create_token()
        set_token(token)
        local = {"X-USM-Token": token}
        assert agent.get("/api/v1/central", headers=local).json() == {"enrolled": False, "connected": False}

        # 1. enroll the agent (what `usm enroll --server ... --token ...` does)
        enr = cm.post("/api/v1/enrollment-tokens", json={"name": "e2e-node"}).json()
        r = agent.post("/api/v1/central/enroll", json={"server": base, "token": enr["token"]}, headers=local)
        assert r.status_code == 200, r.text
        assert r.json()["name"] == "e2e-node"

        # 2. central sees it online, with live facts
        node = wait_for(lambda: next((n for n in cm.get("/api/v1/nodes").json()
                                      if n["name"] == "e2e-node" and n["status"] == "online"), None),
                        msg="node online")
        assert node["agent_version"] == settings.VERSION
        wait_for(lambda: agent.get("/api/v1/central", headers=local).json()["connected"], msg="agent connected")

        # 3. deploy a project to the node through central, start it, watch it get healthy
        port = free_port()
        spec = {"id": "remote", "cwd": str(tmp_path), "services": [
            svc("web", fixture_cmd("sleeper.py", "--port", str(port)),
                readiness={"type": "tcp", "port": port, "timeout_s": 15},
                actions={"hello": [[sys.executable, "-c", "print('hello from a remote action')"]]})]}
        r = cm.post("/api/v1/nodes/e2e-node/agent/projects", json=spec)
        assert r.status_code in (200, 201), r.text
        r = cm.post("/api/v1/nodes/e2e-node/agent/projects/remote/actions", json={"action": "start"})
        assert r.status_code == 200, r.text

        def web_state():
            st = cm.get("/api/v1/nodes/e2e-node/agent/status").json()
            return next(s["state"] for p in st["projects"] if p["id"] == "remote" for s in p["services"])

        wait_for(lambda: web_state() == "HEALTHY", msg="service HEALTHY via central")

        # 4. status reports reach central (fleet view without asking the node)
        wait_for(lambda: cm.get("/api/v1/nodes/e2e-node").json()["services"]["healthy"] == 1,
                 msg="status report at central")

        # 5. a named action and the logs, remotely
        r = cm.post("/api/v1/nodes/e2e-node/agent/projects/remote/services/web/trains/hello/run")
        assert r.status_code == 200 and r.json()["ok"], r.text
        logs = wait_for(lambda: [ln["text"] for ln in cm.get(
            "/api/v1/nodes/e2e-node/agent/projects/remote/services/web/logs", params={"tail": 200}).json()["lines"]
            if "remote action" in ln["text"]], msg="action output in logs")
        assert logs

        # 6. who did it is recorded on both sides
        audit = cm.get("/api/v1/audit").json()
        assert any(a["action"] == "node.request" and "projects/remote/actions" in a["target"] for a in audit)

        # 7. stop + remove remotely; enrollment cannot be changed from central
        assert cm.post("/api/v1/nodes/e2e-node/agent/projects/remote/actions",
                       json={"action": "stop"}).status_code == 200
        assert web_state() == "STOPPED"
        assert cm.delete("/api/v1/nodes/e2e-node/agent/central").status_code == 403
        assert cm.delete("/api/v1/nodes/e2e-node/agent/projects/remote").status_code in (200, 204)

        # 8. unenroll on the node: central shows it offline
        assert agent.delete("/api/v1/central", headers=local).status_code == 204
        wait_for(lambda: cm.get("/api/v1/nodes/e2e-node").json()["status"] == "offline", msg="node offline")
        assert cm.get("/api/v1/nodes/e2e-node/agent/status").status_code == 503


def test_agent_reconnects_after_central_restart(central_proc, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from main import app
    from settings.settings import settings
    from utilities.security import set_token

    monkeypatch.setattr(settings, "CENTRAL_RECONNECT_MAX_S", 2.0)
    with TestClient(app, base_url="http://127.0.0.1") as agent:
        token = settings.read_or_create_token()
        set_token(token)
        local = {"X-USM-Token": token}
        enr = central_proc.client.post("/api/v1/enrollment-tokens", json={"name": "phoenix"}).json()
        assert agent.post("/api/v1/central/enroll", json={"server": central_proc.base, "token": enr["token"]},
                          headers=local).status_code == 200
        wait_for(lambda: agent.get("/api/v1/central", headers=local).json()["connected"], msg="connected")

        central_proc.stop()
        wait_for(lambda: not agent.get("/api/v1/central", headers=local).json()["connected"], msg="disconnected")
        central_proc.start()  # same port, same database

        wait_for(lambda: agent.get("/api/v1/central", headers=local).json()["connected"], timeout=30,
                 msg="reconnected")
        wait_for(lambda: central_proc.client.get("/api/v1/nodes/phoenix").json()["status"] == "online",
                 msg="online again at central")
        assert central_proc.client.get("/api/v1/nodes/phoenix/agent/status").status_code == 200
        agent.delete("/api/v1/central", headers=local)
