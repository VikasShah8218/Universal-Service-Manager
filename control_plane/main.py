"""USM Central Manager: one place to see and control every node.

Run:   py main.py                       (listens on 0.0.0.0:7400)
Docs:  http://<host>:7400/docs
Agents connect to ws(s)://<host>:7400/agent/v1/connect after `usm enroll`.
"""

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from tortoise.contrib.fastapi import RegisterTortoise

from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.auth.services import ensure_admin_user
from app.gateway.router import router as gateway_router
from app.nodes.router import router as nodes_router
from app.proxy.router import router as proxy_router
from database.config import TORTOISE_ORM
from database.startup import DatabaseStartupError, check_driver, describe
from settings.settings import settings

logging.basicConfig(level=settings.LOG_LEVEL, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
logger = logging.getLogger("usm.central")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    check_driver(settings.db_url)
    async with RegisterTortoise(app, config=TORTOISE_ORM, generate_schemas=True):
        password = await ensure_admin_user()
        if password:
            logger.warning("first start: login with user '%s' and password '%s' (change it!)",
                           settings.ADMIN_USERNAME, password)
        logger.info("%s v%s on %s:%s (db: %s)", settings.APP_NAME, settings.VERSION, settings.HOST, settings.PORT,
                    describe(settings.db_url))
        yield


app = FastAPI(title=settings.APP_NAME, version=settings.VERSION, lifespan=lifespan)
if settings.CORS_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])

for r in (auth_router, nodes_router, proxy_router, audit_router, gateway_router):
    app.include_router(r)


@app.get("/api/v1/health", tags=["System"])
async def health():
    return {"ok": True, "service": settings.APP_NAME, "version": settings.VERSION}


# ---------------------------------------------------------------- web UI (client/dist), if built


@app.get("/{full_path:path}", include_in_schema=False)
def web_ui(full_path: str):  # sync: FastAPI runs it in a thread (file system access)
    root: Path = settings.UI_DIR
    index = root / "index.html"
    if full_path.startswith(("api/", "agent/")) or not index.is_file():
        raise HTTPException(404, "not found")
    candidate = (root / full_path).resolve()
    if full_path and candidate.is_file() and candidate.is_relative_to(root.resolve()):
        return FileResponse(candidate)
    return FileResponse(index)  # client-side routing


if __name__ == "__main__":
    try:
        check_driver(settings.db_url)
    except DatabaseStartupError as e:
        logger.error("startup failed: %s", e)
        sys.exit(3)
    uvicorn.run(app, host=settings.HOST, port=settings.PORT, log_level=settings.LOG_LEVEL.lower(),
                ws_ping_interval=20, ws_ping_timeout=20)
