from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.audit.models import AuditLog
from app.auth.services import current_user

router = APIRouter(prefix="/api/v1", tags=["Audit"], dependencies=[Depends(current_user)])


class AuditOut(BaseModel):
    id: int
    ts: datetime
    actor: str
    action: str
    target: str
    outcome: str
    detail: str | None


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(limit: int = Query(100, ge=1, le=1000), target: str | None = None):
    qs = AuditLog.all()
    if target:
        qs = qs.filter(target__icontains=target)
    return await qs.order_by("-id").limit(limit)
