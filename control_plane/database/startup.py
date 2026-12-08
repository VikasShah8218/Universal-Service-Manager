"""Database checks at startup, with one readable error line instead of a traceback."""

import importlib.util

_DRIVERS = {"postgres": "asyncpg", "postgresql": "asyncpg", "asyncpg": "asyncpg", "mysql": "asyncmy"}


class DatabaseStartupError(RuntimeError):
    pass


def check_driver(db_url: str) -> None:
    scheme = db_url.split("://", 1)[0].lower()
    if scheme == "sqlite":
        return
    module = _DRIVERS.get(scheme)
    if module is None:
        raise DatabaseStartupError(f"unsupported DATABASE_URL scheme {scheme!r}")
    if importlib.util.find_spec(module) is None:
        raise DatabaseStartupError(
            f"DATABASE_URL uses {scheme} but the driver '{module}' is not installed: run `pip install {module}`"
        )


def describe(db_url: str) -> str:
    if "@" not in db_url:
        return db_url
    scheme, rest = db_url.split("://", 1)
    creds, host = rest.rsplit("@", 1)
    return f"{scheme}://{creds.split(':', 1)[0]}:***@{host}"
