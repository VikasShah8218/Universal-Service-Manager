from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.events.services import audit
from app.node_sync import services as link
from app.node_sync.identity import delete_identity
from utilities.security import actor, require_token

router = APIRouter(prefix="/api/v1/central", tags=["Central link"], dependencies=[Depends(require_token)])


class EnrollIn(BaseModel):
    server: str = Field(pattern=r"^https?://")
    token: str = Field(min_length=8)
    name: str | None = None


@router.get("")
async def central_state():
    """Is this node enrolled to a Central Manager, and is it connected right now?"""
    current = link.current_link()
    return current.state() if current else {"enrolled": False, "connected": False}


@router.post("/enroll")
async def enroll(body: EnrollIn, request: Request):
    if request.headers.get("x-usm-client", "").startswith("central:"):
        raise HTTPException(403, "enrollment can only be changed on the node itself")
    try:
        identity = await link.enroll(request.app, body.server, body.token, body.name)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e)) from e
    await audit(actor(request), "central.enroll", body.server, detail=f"node {identity.name}")
    return {"enrolled": True, **identity.public()}


@router.delete("", status_code=204)
async def unenroll(request: Request):
    """Disconnect from central and forget the identity (services keep running)."""
    if request.headers.get("x-usm-client", "").startswith("central:"):
        raise HTTPException(403, "enrollment can only be changed on the node itself")
    await link.stop_link()
    delete_identity()
    await audit(actor(request), "central.unenroll", "-")
