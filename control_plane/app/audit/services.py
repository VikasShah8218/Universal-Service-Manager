import logging

from app.audit.models import AuditLog

logger = logging.getLogger("usm.central.audit")


async def audit(actor: str, action: str, target: str, outcome: str = "ok", detail: str | None = None) -> None:
    try:
        await AuditLog.create(actor=actor[:128], action=action[:64], target=target[:512], outcome=outcome[:16],
                              detail=detail)
    except Exception as e:  # auditing must never break the request
        logger.warning("audit write failed (%s %s %s): %s", actor, action, target, e)
