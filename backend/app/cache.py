from __future__ import annotations

import json
import logging
import random
from typing import Any

from .config import settings

logger = logging.getLogger("medtrace.cache")
_client = None
_failed = False


def get_client():
    global _client, _failed
    if not settings.redis_url or _failed:
        return None
    if _client is None:
        try:
            import redis
            _client = redis.Redis.from_url(
                settings.redis_url, decode_responses=True,
                socket_connect_timeout=0.25, socket_timeout=0.25,
            )
            _client.ping()
        except Exception:
            _failed = True
            _client = None
            logger.warning("Redis unavailable; using database fallback")
    return _client


def get_json(key: str) -> Any | None:
    client = get_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except Exception:
        return None


def set_json(key: str, value: Any, ttl: int = 45) -> None:
    client = get_client()
    if client is None:
        return
    try:
        client.setex(key, ttl + random.randint(-5, 8), json.dumps(value, ensure_ascii=False))
    except Exception:
        pass


def cache_mode() -> str:
    return "redis" if get_client() is not None else "in_process"
