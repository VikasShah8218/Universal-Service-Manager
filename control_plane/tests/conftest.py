import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="usm-central-test-")
os.environ["ADMIN_PASSWORD"] = "admin-password-1"
os.environ["UI_DIR"] = os.path.join(os.environ["DATA_DIR"], "no-ui")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from settings.settings import settings  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite://{(tmp_path / 'c.sqlite3').as_posix()}")
    from database import config

    monkeypatch.setitem(config.TORTOISE_ORM["connections"], "default", settings.db_url)
    from main import app

    with TestClient(app) as c:
        yield c


def login(client, username="admin", password="admin-password-1") -> dict:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
