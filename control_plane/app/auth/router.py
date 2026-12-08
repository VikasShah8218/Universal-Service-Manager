from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.audit.services import audit
from app.auth.models import AuthToken, User
from app.auth.schemas import LoginIn, LoginOut, PasswordIn, UserCreateIn, UserOut
from app.auth.services import authenticate, current_user, hash_password, issue_token, require_admin

router = APIRouter(prefix="/api/v1", tags=["Auth"])


@router.post("/auth/login", response_model=LoginOut)
async def login(body: LoginIn, request: Request):
    user = await authenticate(body.username, body.password)
    if user is None:
        await audit(f"user:{body.username}", "auth.login", "central", outcome="denied")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong username or password")
    token, expires = await issue_token(user)
    await audit(f"user:{user.username}", "auth.login", "central")
    return {"token": token, "expires_at": expires, "user": user}


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, user: User = Depends(current_user)):
    await AuthToken.filter(id=request.state.token_id).delete()


@router.get("/auth/me", response_model=UserOut)
async def me(user: User = Depends(current_user)):
    return user


@router.get("/users", response_model=list[UserOut])
async def list_users(_: User = Depends(require_admin)):
    return await User.all().order_by("username")


@router.post("/users", response_model=UserOut, status_code=201)
async def create_user(body: UserCreateIn, admin: User = Depends(require_admin)):
    if await User.exists(username=body.username):
        raise HTTPException(status.HTTP_409_CONFLICT, f"user '{body.username}' already exists")
    user = await User.create(username=body.username, password_hash=hash_password(body.password),
                             is_admin=body.is_admin)
    await audit(f"user:{admin.username}", "user.create", body.username)
    return user


@router.put("/users/{username}/password", status_code=204)
async def set_password(username: str, body: PasswordIn, user: User = Depends(current_user)):
    if user.username != username and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin rights required")
    target = await User.get_or_none(username=username)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"user '{username}' not found")
    target.password_hash = hash_password(body.password)
    await target.save(update_fields=["password_hash"])
    await AuthToken.filter(user=target).delete()  # log out everywhere
    await audit(f"user:{user.username}", "user.password", username)
