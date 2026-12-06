"""Post-commit notifications on Redis channel org:<id>:events. Best effort by design: the
database already holds the durable record; if Redis is down the UI just refetches."""

import json
import logging

import redis

from app.config import get_settings

log = logging.getLogger(__name__)
_client: redis.Redis | None = None


def channel(org_id: int) -> str:
    return f"org:{org_id}:events"


def publish(org_id: int, kind: str, **data) -> bool:
    global _client
    try:
        if _client is None:
            _client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=1)
        _client.publish(channel(org_id), json.dumps({"kind": kind, **data}, default=str))
        return True
    except redis.RedisError:
        log.warning("event publish failed (%s); state is committed, clients will refetch", kind)
        return False
