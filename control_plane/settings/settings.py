from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "USM Central Manager"
    VERSION: str = "3.0.0.dev0"
    # Agents and clients connect here. Put it behind a TLS reverse proxy (Caddy/nginx) in production.
    HOST: str = "0.0.0.0"
    PORT: int = 7400
    LOG_LEVEL: str = "INFO"

    DATA_DIR: Path = BASE_DIR / "data"
    # Default: SQLite file in DATA_DIR. Production: postgres://user:pass@host:5432/usm_central
    DATABASE_URL: str | None = None

    # First start with no users creates this admin. Password: ADMIN_PASSWORD, or a random one
    # written to DATA_DIR/initial-admin-password.txt
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str | None = None

    SESSION_DAYS: int = 30
    ENROLL_TOKEN_HOURS: int = 24

    HEARTBEAT_INTERVAL_S: float = 10.0
    STATUS_INTERVAL_S: float = 15.0
    STALE_AFTER_S: float = 35.0  # connected but silent this long -> "stale"
    PROXY_TIMEOUT_S: float = 60.0

    # Browser origins allowed to call the API directly (the dev UI uses a proxy and needs none)
    CORS_ORIGINS: list[str] = []
    # Built web UI (client/dist) served at "/" when present
    UI_DIR: Path = BASE_DIR.parent / "client" / "dist"

    @property
    def db_url(self) -> str:
        return self.DATABASE_URL or f"sqlite://{(self.DATA_DIR / 'central.sqlite3').as_posix()}"

    def ensure_dirs(self) -> None:
        self.DATA_DIR.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
