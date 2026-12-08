"""Passwords (scrypt), tokens (random, stored hashed) and the request dependencies."""

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status

from app.auth.models import AuthToken, User
from settings.settings import settings

logger = logging.getLogger("usm.central.auth")

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r),
                                p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def utcnow() -> datetime:
    return datetime.now(UTC)


async def issue_token(user: User, name: str = "login", days: int | None = None) -> tuple[str, datetime]:
    token = "usm_" + secrets.token_urlsafe(32)
    expires = utcnow() + timedelta(days=days or settings.SESSION_DAYS)
    await AuthToken.create(user=user, token_hash=token_hash(token), name=name, expires_at=expires)
    return token, expires


async def authenticate(username: str, password: str) -> User | None:
    user = await User.get_or_none(username=username, is_active=True)
    if user is None:
        hash_password(password)  # same cost either way: no username probing by timing
        return None
    return user if verify_password(password, user.password_hash) else None


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


async def current_user(request: Request) -> User:
    token = _bearer(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "login required", headers={"WWW-Authenticate": "Bearer"})
    row = await AuthToken.get_or_none(token_hash=token_hash(token)).prefetch_related("user")
    if row is None or row.expires_at < utcnow() or not row.user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired or invalid",
                            headers={"WWW-Authenticate": "Bearer"})
    now = utcnow()
    if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=5):
        row.last_used_at = now
        await row.save(update_fields=["last_used_at"])
    request.state.user = row.user
    request.state.token_id = row.id
    return row.user


async def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin rights required")
    return user


async def ensure_admin_user() -> str | None:
    """First start: create the admin user. Returns the generated password (if one was generated)."""
    if await User.exists():
        return None
    password = settings.ADMIN_PASSWORD
    generated = None
    if not password:
        password = generated = secrets.token_urlsafe(12)
        path = settings.DATA_DIR / "initial-admin-password.txt"
        path.write_text(f"username: {settings.ADMIN_USERNAME}\npassword: {password}\n", encoding="utf-8")
        logger.warning("created admin user '%s'; password written to %s", settings.ADMIN_USERNAME, path)
    await User.create(username=settings.ADMIN_USERNAME, password_hash=hash_password(password), is_admin=True)
    return generated
