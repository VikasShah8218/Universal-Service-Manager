"""Bring the database schema up to date when the manager starts.

SQLite (the default) uses the Aerich migrations in ./migrations; the file is
backed up before any pending migration runs. Other databases (e.g. Postgres via
DATABASE_URL) get missing tables created in place.

Every failure is turned into a DatabaseStartupError with one readable line, so a
Windows service / systemd log says *why* the manager can't start instead of a
traceback loop.
"""

import asyncio
import contextvars
import importlib.util
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from database.config import TORTOISE_ORM
from settings.settings import BASE_DIR

logger = logging.getLogger("usm.database")

MIGRATIONS_DIR = BASE_DIR / "migrations"
BACKUPS_KEEP = 5

# URL scheme -> (python module that must be importable, pip package to install)
_DRIVERS = {
    "postgres": ("asyncpg", "asyncpg"),
    "postgresql": ("asyncpg", "asyncpg"),
    "asyncpg": ("asyncpg", "asyncpg"),
    "psycopg": ("psycopg", "psycopg[binary]"),
    "mysql": ("asyncmy", "asyncmy"),
    "mssql": ("asyncodbc", "asyncodbc"),
}


class DatabaseStartupError(RuntimeError):
    """The database can't be used; the message says what to do."""


@dataclass
class MigrationResult:
    mode: str  # "migrations" | "schema"
    applied: list[str] = field(default_factory=list)
    backup_path: Path | None = None


def db_scheme(db_url: str) -> str:
    return db_url.split("://", 1)[0].lower()


def sqlite_path(db_url: str) -> Path | None:
    """File path of a sqlite:// URL, None for in-memory databases."""
    rest = db_url.split("://", 1)[1].split("?", 1)[0]
    if not rest or rest == ":memory:":
        return None
    return Path(rest)


def check_driver(db_url: str) -> None:
    scheme = db_scheme(db_url)
    if scheme == "sqlite":
        return
    if scheme not in _DRIVERS:
        raise DatabaseStartupError(f"unsupported DATABASE_URL scheme {scheme!r}")
    module, package = _DRIVERS[scheme]
    if importlib.util.find_spec(module) is None:
        raise DatabaseStartupError(
            f"DATABASE_URL uses {scheme} but the driver '{module}' is not installed. "
            f"Run `pip install {package}` in this Python environment, "
            f"or remove DATABASE_URL to use the built-in SQLite database."
        )


def _describe(db_url: str) -> str:
    """URL without the password, for messages."""
    if "@" not in db_url:
        return db_url
    scheme, rest = db_url.split("://", 1)
    creds, host = rest.rsplit("@", 1)
    user = creds.split(":", 1)[0]
    return f"{scheme}://{user}:***@{host}"


def _backup_sqlite(path: Path, data_dir: Path) -> Path | None:
    if not path.exists() or path.stat().st_size == 0:
        return None
    backups = data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    target = backups / f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}"
    shutil.copy2(path, target)
    old = sorted(backups.glob(f"{path.stem}-*{path.suffix}"))[:-BACKUPS_KEEP]
    for f in old:
        f.unlink(missing_ok=True)
    return target


def _import_aerich():
    """Import aerich without letting it switch Windows to the selector event loop."""
    policy = asyncio.get_event_loop_policy()
    try:
        from aerich import Command
    finally:
        asyncio.set_event_loop_policy(policy)
    return Command


async def _migrate_sqlite(db_url: str, data_dir: Path, config: dict) -> MigrationResult:
    Command = _import_aerich()
    path = sqlite_path(db_url)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
    had_data = path is not None and path.exists() and path.stat().st_size > 0
    result = MigrationResult(mode="migrations")
    async with Command(tortoise_config=config, app="models", location=str(MIGRATIONS_DIR)) as cmd:
        await cmd.init()
        try:
            pending = await cmd.heads()
        except Exception:  # no aerich table yet: new or pre-migrations database
            pending = ["all"]
        if pending and had_data:
            result.backup_path = _backup_sqlite(path, data_dir)
        if pending:
            result.applied = await cmd.upgrade(run_in_transaction=True)
    return result


async def _create_schema(config: dict) -> MigrationResult:
    from tortoise import Tortoise

    await Tortoise.init(config=config)
    try:
        await Tortoise.generate_schemas(safe=True)
    finally:
        await Tortoise.close_connections()
    return MigrationResult(mode="schema")


async def migrate_database(db_url: str, data_dir: Path, config: dict | None = None) -> MigrationResult:
    """Make the schema current. Raises DatabaseStartupError with a readable reason."""
    config = config or TORTOISE_ORM
    check_driver(db_url)

    async def run() -> MigrationResult:
        if db_scheme(db_url) == "sqlite":
            return await _migrate_sqlite(db_url, data_dir, config)
        return await _create_schema(config)

    def isolated() -> MigrationResult:
        # Tortoise keeps its connections in context variables: run in an empty context
        # (own thread + event loop) so we never disturb, or inherit, the app's Tortoise.
        return contextvars.Context().run(asyncio.run, run())

    try:
        return await asyncio.get_running_loop().run_in_executor(None, isolated)
    except DatabaseStartupError:
        raise
    except Exception as e:  # driver/connection/permission errors come in many types
        raise DatabaseStartupError(f"cannot use database {_describe(db_url)}: {type(e).__name__}: {e}") from e
