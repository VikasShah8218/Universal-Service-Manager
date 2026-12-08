import json
import threading

import pytest
from starlette.websockets import WebSocketDisconnect

from conftest import login
from usm_common import protocol as p


def enroll(client, h, name=None) -> dict:
    tok = client.post("/api/v1/enrollment-tokens", json={"name": name, "labels": {"role": "nvr"}}, headers=h)
    assert tok.status_code == 201, tok.text
    assert "enroll --server" in tok.json()["command"]
    r = client.post("/api/v1/enroll", json={"token": tok.json()["token"], "hostname": "Box-1"})
    assert r.status_code == 200, r.text
    again = client.post("/api/v1/enroll", json={"token": tok.json()["token"], "hostname": "Box-2"})
    assert again.status_code == 401  # single use
    return r.json()


def hello(node_id: str) -> str:
    return p.encode(p.make(p.Hello(agent_version="0.2.0", protocol_versions=[1], node_id=node_id, boot_id="b",
                                   hostname="Box-1", os="windows", labels={"site": "office"})))


def connect(client, ident):
    return client.websocket_connect("/agent/v1/connect", headers={
        "X-USM-Node-Id": ident["node_id"], "Authorization": f"Bearer {ident['node_secret']}"})


# ---------------------------------------------------------------- auth


def test_login_and_roles(client):
    assert client.get("/api/v1/health").json()["ok"]
    assert client.get("/api/v1/nodes").status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    h = login(client)
    assert client.get("/api/v1/auth/me", headers=h).json()["is_admin"]

    assert client.post("/api/v1/users", json={"username": "viewer", "password": "viewer-pass"},
                       headers=h).status_code == 201
    v = login(client, "viewer", "viewer-pass")
    assert client.get("/api/v1/nodes", headers=v).status_code == 200
    assert client.post("/api/v1/enrollment-tokens", json={}, headers=v).status_code == 403

    assert client.post("/api/v1/auth/logout", headers=v).status_code == 204
    assert client.get("/api/v1/auth/me", headers=v).status_code == 401
    audit = client.get("/api/v1/audit", headers=h).json()
    assert any(a["action"] == "auth.login" and a["outcome"] == "denied" for a in audit)


# ---------------------------------------------------------------- enrollment + gateway


def test_enroll_connect_heartbeat_status(client):
    h = login(client)
    ident = enroll(client, h)
    assert ident["name"] == "box-1"

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/agent/v1/connect", headers={
                "X-USM-Node-Id": ident["node_id"], "Authorization": "Bearer wrong"}) as ws:
            ws.receive_text()

    node = client.get("/api/v1/nodes/box-1", headers=h).json()
    assert node["status"] == "offline" and node["labels"] == {"role": "nvr"}

    with connect(client, ident) as ws:
        ws.send_text(hello(ident["node_id"]))
        welcome = p.decode(ws.receive_text()).parsed()
        assert isinstance(welcome, p.Welcome) and welcome.node_id == ident["node_id"]

        ws.send_text(p.encode(p.make(p.Heartbeat(uptime_s=5, cpu_percent=12.5, memory_percent=40))))
        status = {"projects": [{"id": "shah-nvr", "services": [
            {"id": "central-manager", "state": "HEALTHY"}, {"id": "media-node", "state": "FAILED", "message": "x"}]}],
            "system": {"version": "0.2.0"}}
        ws.send_text(p.encode(p.make(p.StatusReport(**status))))
        # a round trip guarantees the frames above were processed
        _proxy_roundtrip(client, h, ws, ident)

        nodes = client.get("/api/v1/nodes", headers=h).json()
        assert nodes[0]["status"] == "online"
        assert nodes[0]["heartbeat"]["cpu_percent"] == 12.5
        assert nodes[0]["services"] == {"total": 2, "healthy": 1, "failing": 1}
        assert nodes[0]["os"] == "windows"
        ov = client.get("/api/v1/overview", headers=h).json()
        assert ov["nodes_online"] == 1 and ov["failing"][0]["service"] == "media-node"

    assert client.get("/api/v1/nodes/box-1", headers=h).json()["status"] == "offline"
    # last known state is kept while offline
    assert client.get("/api/v1/nodes/box-1", headers=h).json()["last_status"]["projects"][0]["id"] == "shah-nvr"


def _proxy_roundtrip(client, h, ws, ident):
    result = {}

    def call():
        result["r"] = client.post(f"/api/v1/nodes/{ident['node_id']}/agent/projects/demo/actions?x=1",
                                  json={"action": "start"}, headers=h)

    t = threading.Thread(target=call)
    t.start()
    req = p.decode(ws.receive_text()).parsed()
    assert isinstance(req, p.HttpRequest)
    assert req.method == "POST" and req.path == "projects/demo/actions" and req.query == "x=1"
    assert json.loads(req.body) == {"action": "start"} and req.actor == "central:admin"
    ws.send_text(p.encode(p.make(p.HttpResponse(request_id=req.request_id, status=201, body='{"ok": true}',
                                                content_type="application/json"))))
    t.join(10)
    assert result["r"].status_code == 201 and result["r"].json() == {"ok": True}


def test_proxy_offline_and_readonly(client):
    h = login(client)
    ident = enroll(client, h, name="edge")
    assert client.get("/api/v1/nodes/edge/agent/status", headers=h).status_code == 503
    assert client.get("/api/v1/nodes/nope/agent/status", headers=h).status_code == 404
    client.post("/api/v1/users", json={"username": "ro", "password": "readonly-1"}, headers=h)
    ro = login(client, "ro", "readonly-1")
    with connect(client, ident) as ws:
        ws.send_text(hello(ident["node_id"]))
        ws.receive_text()
        r = client.post("/api/v1/nodes/edge/agent/projects/x/actions", json={}, headers=ro)
        assert r.status_code == 403


def test_delete_node_cuts_connection(client):
    h = login(client)
    ident = enroll(client, h)
    with connect(client, ident) as ws:
        ws.send_text(hello(ident["node_id"]))
        ws.receive_text()
        assert client.delete("/api/v1/nodes/box-1", headers=h).status_code == 204
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
    with pytest.raises(WebSocketDisconnect):
        with connect(client, ident) as ws:  # secret no longer valid
            ws.receive_text()


def test_handshake_must_start_with_hello(client):
    h = login(client)
    ident = enroll(client, h)
    with connect(client, ident) as ws:
        ws.send_text(p.encode(p.make(p.Heartbeat(uptime_s=1))))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


def test_rename_and_labels(client):
    h = login(client)
    enroll(client, h)
    r = client.patch("/api/v1/nodes/box-1", json={"name": "office-pc", "labels": {"role": "media"}}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "office-pc"
    assert client.get("/api/v1/nodes/office-pc", headers=h).json()["labels"] == {"role": "media"}
