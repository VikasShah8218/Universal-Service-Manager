from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "projects" (
    "id" VARCHAR(64) NOT NULL PRIMARY KEY,
    "name" VARCHAR(128),
    "description" TEXT NOT NULL,
    "autostart" INT NOT NULL,
    "cwd" VARCHAR(1024),
    "env" JSON NOT NULL,
    "env_file" VARCHAR(1024),
    "created_at" TIMESTAMP NOT NULL,
    "updated_at" TIMESTAMP NOT NULL
) /* A group of services managed together (e.g. Shah-NVR). */;
CREATE TABLE IF NOT EXISTS "services" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "service_id" VARCHAR(64) NOT NULL,
    "position" INT NOT NULL,
    "name" VARCHAR(128),
    "enabled" INT NOT NULL,
    "kind" VARCHAR(16) NOT NULL,
    "command" JSON NOT NULL,
    "shell" INT NOT NULL,
    "cwd" VARCHAR(1024),
    "env" JSON NOT NULL,
    "env_file" VARCHAR(1024),
    "depends_on" JSON NOT NULL,
    "readiness" JSON,
    "health_checks" JSON NOT NULL,
    "start_period_s" REAL NOT NULL,
    "restart_policy" JSON NOT NULL,
    "stop_policy" JSON NOT NULL,
    "log_policy" JSON NOT NULL,
    "created_at" TIMESTAMP NOT NULL,
    "updated_at" TIMESTAMP NOT NULL,
    "project_id" VARCHAR(64) NOT NULL REFERENCES "projects" ("id") ON DELETE CASCADE,
    CONSTRAINT "uid_services_project_82d14e" UNIQUE ("project_id", "service_id")
) /* Configuration of one service. Its runtime state lives in app.runtime.models.ServiceRuntime. */;
CREATE TABLE IF NOT EXISTS "service_runtime" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "project_id" VARCHAR(64) NOT NULL,
    "service_id" VARCHAR(64) NOT NULL,
    "desired" VARCHAR(16) NOT NULL,
    "pid" INT,
    "create_time" REAL,
    "job_name" VARCHAR(128),
    "started_at" REAL,
    "updated_at" TIMESTAMP NOT NULL,
    CONSTRAINT "uid_service_run_project_b936f3" UNIQUE ("project_id", "service_id")
) /* What the manager must remember about a service across its own restarts. */;
CREATE TABLE IF NOT EXISTS "system_state" (
    "key" VARCHAR(64) NOT NULL PRIMARY KEY,
    "value" TEXT NOT NULL
) /* Small key/value facts about the manager itself (e.g. last seen boot time). */;
CREATE TABLE IF NOT EXISTS "audit_log" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "ts" TIMESTAMP NOT NULL,
    "actor" VARCHAR(64) NOT NULL,
    "action" VARCHAR(64) NOT NULL,
    "target" VARCHAR(256) NOT NULL,
    "outcome" VARCHAR(16) NOT NULL,
    "detail" TEXT
) /* Who asked for what (every config change and start/stop action). */;
CREATE TABLE IF NOT EXISTS "events" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "ts" TIMESTAMP NOT NULL,
    "project_id" VARCHAR(64),
    "service_id" VARCHAR(64),
    "kind" VARCHAR(32) NOT NULL,
    "message" TEXT NOT NULL,
    "data" JSON
) /* Something that happened to a service: state change, crash, restart, spawn error, ... */;
CREATE INDEX IF NOT EXISTS "idx_events_ts_9388cd" ON "events" ("ts");
CREATE INDEX IF NOT EXISTS "idx_events_project_1433de" ON "events" ("project_id");
CREATE TABLE IF NOT EXISTS "aerich" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "version" VARCHAR(255) NOT NULL,
    "app" VARCHAR(100) NOT NULL,
    "content" JSON NOT NULL
);"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        """


MODELS_STATE = (
    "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"
)
