"""
Redis, for short-lived data that every server process and worker shares: the recent real-time events (see
common/realtime.py). It is the cache's Redis (settings.REDIS_URL), and every key here starts with `cscas:`, apart from
the cache's own keys.

Call `redis.client()` each time rather than keeping the client: tests replace it with an in-memory Redis
(conftest.py).
"""
from datetime import timedelta
from functools import cache

import redis
from django.conf import settings

PREFIX = 'cscas'


@cache
def client() -> redis.Redis:
    """The client, made on first use. Replies are text, not bytes."""
    return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def key(*parts) -> str:
    """The key for these parts: key('events', 'company') is 'cscas:events:company'."""
    return ':'.join([PREFIX, *map(str, parts)])


def once(name: str, within: timedelta) -> bool:
    """True the first time it's called with `name`, and False if called with it again `within` that time."""
    return bool(client().set(key('once', name), 1, nx=True, ex=within))
