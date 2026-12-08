"""This node's identity at the Central Manager (DATA_DIR/identity/node.json)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from settings.settings import settings


@dataclass
class NodeIdentity:
    server: str  # http(s)://central:7400
    node_id: str
    node_secret: str
    name: str

    @property
    def ws_url(self) -> str:
        base = self.server.rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[8:]
        elif base.startswith("http://"):
            base = "ws://" + base[7:]
        return f"{base}/agent/v1/connect"

    def public(self) -> dict:
        return {"server": self.server, "node_id": self.node_id, "name": self.name}


def identity_path() -> Path:
    return settings.DATA_DIR / "identity" / "node.json"


def load_identity() -> NodeIdentity | None:
    try:
        data = json.loads(identity_path().read_text(encoding="utf-8"))
        return NodeIdentity(**{k: data[k] for k in ("server", "node_id", "node_secret", "name")})
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        return None


def save_identity(identity: NodeIdentity) -> None:
    path = identity_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(identity), indent=2), encoding="utf-8")
    if os.name == "posix":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def delete_identity() -> None:
    identity_path().unlink(missing_ok=True)
