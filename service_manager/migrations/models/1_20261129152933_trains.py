from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "train_runs" (
    "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    "project_id" VARCHAR(64) NOT NULL,
    "service_id" VARCHAR(64) NOT NULL,
    "name" VARCHAR(64) NOT NULL,
    "reason" VARCHAR(16) NOT NULL,
    "step" INT NOT NULL,
    "steps" INT NOT NULL,
    "command" TEXT NOT NULL,
    "attempt" INT NOT NULL,
    "ok" INT NOT NULL,
    "exit_code" INT,
    "error" TEXT,
    "started_at" TIMESTAMP NOT NULL,
    "duration_s" REAL NOT NULL
) /* One executed train step (pre_start, install, a named action, ...). */;
CREATE INDEX IF NOT EXISTS "idx_train_runs_project_211d36" ON "train_runs" ("project_id", "service_id");
        ALTER TABLE "services" ADD "actions" JSON NOT NULL DEFAULT '{}';
        ALTER TABLE "services" ADD "trains" JSON NOT NULL DEFAULT '{}';"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "services" DROP COLUMN "actions";
        ALTER TABLE "services" DROP COLUMN "trains";
        DROP TABLE IF EXISTS "train_runs";"""


MODELS_STATE = (
    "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"
    "nZptuLMZbmDst92mJ8+hfAschQ"
)
