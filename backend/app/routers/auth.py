from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from ..deps import CurrentUser, DbSession, audit
from ..errors import AppError
from ..models import User
from ..schemas import LoginRequest
from ..security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["身份与会话"])


def user_dto(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "permissions": user.permissions,
        "purposes": user.purposes,
    }


@router.post("/login")
def login(payload: LoginRequest, db: DbSession, request: Request):
    user = db.scalar(select(User).where(User.username == payload.username.strip(), User.active.is_(True)))
    if not user or not verify_password(payload.password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "用户名或密码不正确")
    token = create_access_token(user.username, user.role)
    audit(db, request, user, "auth.login", resource_type="session", details={"role": user.role})
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_in": 28800, "user": user_dto(user)}


@router.get("/me")
def me(user: CurrentUser):
    # Direct user object is the web contract; nested form supports OIDC gateway adapters.
    return {**user_dto(user), "user": user_dto(user)}
