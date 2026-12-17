from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from contextvars import ContextVar
from typing import Annotated

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .errors import AppError
from .models import PatientGrant, User
from .security import decode_access_token

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(401, "AUTHENTICATION_REQUIRED", "请先登录后再访问")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "TOKEN_EXPIRED", "登录已过期，请重新登录") from exc
    except jwt.PyJWTError as exc:
        raise AppError(401, "INVALID_TOKEN", "访问凭证无效") from exc
    user = db.scalar(select(User).where(User.username == payload["sub"], User.active.is_(True)))
    if not user:
        raise AppError(401, "USER_INACTIVE", "用户不存在或已停用")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: str) -> Callable:
    def dependency(user: CurrentUser) -> User:
        if "*" not in user.permissions and permission not in user.permissions:
            raise AppError(403, "ACTION_FORBIDDEN", "当前角色没有执行此操作的权限")
        return user

    return dependency


def validate_purpose(user: User, selected: str) -> str:
    allowed = set(user.purposes or [])
    if "*" not in allowed and selected not in allowed:
        raise AppError(403, "PURPOSE_FORBIDDEN", f"当前账号不能以 {selected} 用途访问数据")
    return selected


def resolve_purpose(
    user: CurrentUser,
    purpose: str = "clinical_care",
    x_purpose: Annotated[str | None, Header(alias="X-Purpose")] = None,
) -> str:
    return validate_purpose(user, x_purpose or purpose)


def purpose_dependency(
    user: CurrentUser,
    purpose: str = "clinical_care",
    x_purpose: Annotated[str | None, Header(alias="X-Purpose")] = None,
) -> str:
    return validate_purpose(user, x_purpose or purpose)


Purpose = Annotated[str, Depends(purpose_dependency)]


def authorized_patient_ids(db: Session, user: User, purpose: str) -> set[str] | None:
    """None means all patients (explicit local administrator demo policy)."""
    if user.role == "admin" or "*" in (user.permissions or []):
        return None
    rows = db.scalars(
        select(PatientGrant.patient_id).where(
            PatientGrant.subject_id == user.username,
            PatientGrant.purpose == purpose,
        )
    ).all()
    now = datetime.now(timezone.utc)
    valid = set()
    for grant in db.scalars(
        select(PatientGrant).where(
            PatientGrant.subject_id == user.username,
            PatientGrant.purpose == purpose,
        )
    ):
        if grant.valid_until is None:
            valid.add(grant.patient_id)
            continue
        expires = grant.valid_until
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires > now:
            valid.add(grant.patient_id)
    return valid


def ensure_patient_access(db: Session, user: User, purpose: str, patient_id: str) -> None:
    allowed = authorized_patient_ids(db, user, purpose)
    if allowed is not None and patient_id not in allowed:
        # Deliberately hide both nonexistent and unauthorized patients.
        raise AppError(404, "RESOURCE_HIDDEN", "当前访问范围内不存在该患者")


request_started_at: ContextVar[float | None] = ContextVar("request_started_at", default=None)


def audit(
    db: Session,
    request: Request | None,
    user: User,
    action: str,
    *,
    patient_id: str | None = None,
    resource_type: str = "api",
    resource_id: str | None = None,
    purpose: str | None = None,
    outcome: str = "success",
    result_count: int | None = None,
    latency_ms: int | None = None,
    details: dict | None = None,
) -> None:
    import time
    from .models import AuditEvent

    request_id = getattr(request.state, "request_id", "system") if request else "system"
    started = request_started_at.get()
    if latency_ms is None and started is not None:
        latency_ms = int((time.perf_counter() - started) * 1000)
    db.add(AuditEvent(
        request_id=request_id, actor=user.username, action=action, patient_id=patient_id,
        resource_type=resource_type, resource_id=resource_id, purpose=purpose, outcome=outcome,
        result_count=result_count, latency_ms=latency_ms, details=details or {},
    ))
