"""Best-effort Redis response caching for authenticated API reads."""

import hashlib
import json
import logging
from typing import Any

from fastapi.encoders import jsonable_encoder
import redis

from app.infrastructure.redis import get_redis_client

logger = logging.getLogger(__name__)

# Short TTLs 
ANALYTICS_TTL_SECONDS = 15
POSTS_TTL_SECONDS = 60
CALENDAR_TTL_SECONDS = 15
BRANDS_TTL_SECONDS = 60


def invalidate_user_dashboard_cache(owner_id: int) -> None:
    for scope in ("posts", "analytics", "calendar"):
        invalidate_response_cache(scope, owner_id)


def _version_key(scope: str, owner_id: int) -> str:
    return f"api-cache:v1:{scope}:{owner_id}:version"


def make_cache_key(scope: str, owner_id: int, params: Any = None) -> str:
    """Build a bounded key from a user scope and canonical request parameters."""
    client = get_redis_client()
    try:
        version = client.get(_version_key(scope, owner_id)) or "0"
    except redis.RedisError:
        logger.exception("Redis cache version read failed | scope=%s", scope)
        version = "0"
    finally:
        try:
            client.close()
        except Exception:
            logger.exception("Failed to close Redis cache client")

    encoded = json.dumps(params or {}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"api-cache:v1:{scope}:{owner_id}:{version}:{digest}"


def get_cached_response(key: str) -> Any | None:
    client = get_redis_client()
    try:
        value = client.get(key)
        if value is None:
            logger.info("API response cache MISS | key=%s", key)
            return None
        response = json.loads(value)
        logger.info("API response cache HIT | key=%s", key)
        return response
    except (redis.RedisError, ValueError, TypeError):
        logger.exception("Redis response cache read failed | key=%s", key)
        return None
    finally:
        try:
            client.close()
        except Exception:
            logger.exception("Failed to close Redis cache client")


def set_cached_response(key: str, value: Any, ttl_seconds: int) -> None:
    client = get_redis_client()
    try:
        client.setex(
            key,
            ttl_seconds,
            json.dumps(jsonable_encoder(value), separators=(",", ":")),
        )
    except (redis.RedisError, TypeError, ValueError):
        logger.exception("Redis response cache write failed | key=%s", key)
    finally:
        try:
            client.close()
        except Exception:
            logger.exception("Failed to close Redis cache client")


def invalidate_response_cache(scope: str, owner_id: int) -> None:
    """Invalidate all entries for this user without wildcard key deletion."""
    client = get_redis_client()
    try:
        client.incr(_version_key(scope, owner_id))
    except redis.RedisError:
        logger.exception(
            "Redis response cache invalidation failed | scope=%s | owner_id=%s",
            scope,
            owner_id,
        )
    finally:
        try:
            client.close()
        except Exception:
            logger.exception("Failed to close Redis cache client")
