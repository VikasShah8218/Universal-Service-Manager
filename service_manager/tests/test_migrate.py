import copy
import sqlite3
from pathlib import Path

import pytest

from database import migrate as m
from database.config import TORTOISE_ORM


def config_for(url: str) -> dict:
    cfg = copy.deepcopy(TORTOISE_ORM)
    cfg["connections"]["default"] = url
    return cfg


def url_for(path: Path) -> str:
    return f"sqlite://{path.as_posix()}"


MIGRATION_FILES = sorted(f.name for f in (m.MIGRATIONS_DIR / "models").glob("[0-9]*_*.py"))


def tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}


async def test_fresh_database_in_folder_with_spaces(tmp_path):
    db = tmp_path / "Mr_ Shah data" / "usm.sqlite3"
    url = url_for(db)

    first = await m.migrate_database(url, tmp_path, config_for(url))
    assert first.mode == "migrations"
    assert first.applied == MIGRATION_FILES
    assert first.backup_path is None  # nothing to back up yet... the file was empty
    assert {"projects", "services", "service_runtime", "events", "aerich"} <= tables(db)

    second = await m.migrate_database(url, tmp_path, config_for(url))
    assert second.applied == [] and second.backup_path is None


async def test_legacy_database_without_aerich_is_adopted(tmp_path):
    """Databases created by the old generate_schemas() (v0.2 schema, no aerich table) keep their data."""
    import asyncio
    import importlib.util

    db = tmp_path / "legacy.sqlite3"
    url = url_for(db)
    spec = importlib.util.spec_from_file_location("v0", m.MIGRATIONS_DIR / "models" / MIGRATION_FILES[0])
    v0 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v0)
    v0_sql = await v0.upgrade(None)
    await asyncio.to_thread(_create_legacy, db, v0_sql)
    with sqlite3.connect(db) as conn:
        conn.execute("insert into system_state(key, value) values ('k', 'v')")
    assert "aerich" not in tables(db)

    result = await m.migrate_database(url, tmp_path, config_for(url))

    assert result.applied  # adopted: aerich bookkeeping added, later migrations applied
    assert result.backup_path is not None and result.backup_path.exists()
    assert "aerich" in tables(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("select value from system_state where key='k'").fetchone() == ("v",)


def _create_legacy(db: Path, sql: str) -> None:
    with sqlite3.connect(db) as conn:
        conn.executescript(sql)
        conn.execute("drop table aerich")


def test_backups_are_rotated(tmp_path):
    db = tmp_path / "usm.sqlite3"
    db.write_bytes(b"x")
    backups = tmp_path / "backups"
    backups.mkdir()
    for i in range(7):
        (backups / f"usm-2026010{i}-000000.sqlite3").write_bytes(b"old")
    m._backup_sqlite(db, tmp_path)
    assert len(list(backups.glob("usm-*.sqlite3"))) == m.BACKUPS_KEEP


async def test_missing_driver_gives_readable_error(monkeypatch, tmp_path):
    monkeypatch.setattr(m.importlib.util, "find_spec", lambda name: None)
    url = "postgres://postgres:secret@localhost:5432/usm"
    with pytest.raises(m.DatabaseStartupError) as e:
        await m.migrate_database(url, tmp_path, config_for(url))
    assert "pip install asyncpg" in str(e.value)
    assert "secret" not in str(e.value)


async def test_connection_error_hides_password(tmp_path, monkeypatch):
    async def boom(config):
        raise OSError("connection refused")

    monkeypatch.setattr(m, "check_driver", lambda url: None)
    monkeypatch.setattr(m, "_create_schema", boom)
    url = "postgres://postgres:secret@db.local:5432/usm"
    with pytest.raises(m.DatabaseStartupError) as e:
        await m.migrate_database(url, tmp_path, config_for(url))
    msg = str(e.value)
    assert "postgres://postgres:***@db.local:5432/usm" in msg and "secret" not in msg
    assert "connection refused" in msg


def test_unknown_scheme():
    with pytest.raises(m.DatabaseStartupError):
        m.check_driver("oracle://x")


def test_sqlite_path():
    assert m.sqlite_path("sqlite://:memory:") is None
    assert m.sqlite_path("sqlite://C:/a b/usm.sqlite3") == Path("C:/a b/usm.sqlite3")


async def test_upgrade_from_v0_keeps_service_rows(tmp_path, monkeypatch):
    """A database at the first migration with services gets the new columns with defaults."""
    import shutil

    db = tmp_path / "v0.sqlite3"
    url = url_for(db)
    only_v0 = tmp_path / "migs"
    (only_v0 / "models").mkdir(parents=True)
    shutil.copy(m.MIGRATIONS_DIR / "models" / MIGRATION_FILES[0], only_v0 / "models")
    monkeypatch.setattr(m, "MIGRATIONS_DIR", only_v0)
    await m.migrate_database(url, tmp_path, config_for(url))
    with sqlite3.connect(db) as conn:
        conn.execute("insert into projects(id, description, autostart, env, created_at, updated_at) "
                     "values ('p', '', 0, '{}', '2026-01-01', '2026-01-01')")
        conn.execute("insert into services(project_id, service_id, position, enabled, kind, command, shell, env, "
                     "depends_on, health_checks, start_period_s, restart_policy, stop_policy, log_policy, "
                     "created_at, updated_at) values ('p', 's', 0, 1, 'long_running', '[\"x\"]', 0, '{}', '[]', "
                     "'[]', 0, '{}', '{}', '{}', '2026-01-01', '2026-01-01')")

    monkeypatch.undo()
    result = await m.migrate_database(url, tmp_path, config_for(url))
    assert result.applied == MIGRATION_FILES[1:]
    assert result.backup_path is not None
    with sqlite3.connect(db) as conn:
        assert conn.execute("select trains, actions from services").fetchone() == ("{}", "{}")
