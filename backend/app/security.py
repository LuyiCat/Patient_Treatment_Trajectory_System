from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from .config import settings

PBKDF2_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), salt.encode(), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def create_access_token(username: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": role,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "iss": "medtrace-local",
        "aud": "medtrace-web",
        "jti": secrets.token_urlsafe(12),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        issuer="medtrace-local",
        audience="medtrace-web",
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
    )


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def encode_cursor(payload: dict[str, Any]) -> str:
    data = {**payload, "exp": int(time.time()) + 86_400}
    body = _b64encode(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    )
    signature = hmac.new(settings.cursor_secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def decode_cursor(token: str, expected: dict[str, Any]) -> dict[str, Any]:
    from .errors import AppError

    try:
        body, supplied = token.split(".", 1)
        expected_signature = hmac.new(
            settings.cursor_secret.encode(), body.encode(), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected_signature, _b64decode(supplied)):
            raise ValueError("signature")
        payload = json.loads(_b64decode(body))
        if payload["exp"] < int(time.time()):
            raise ValueError("expired")
        for key, value in expected.items():
            if payload.get(key) != value:
                raise ValueError(key)
        return payload
    except Exception as exc:
        raise AppError(400, "CURSOR_INVALID", "分页游标已失效，请从第一页重新查询") from exc
