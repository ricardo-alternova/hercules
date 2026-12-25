# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
import json
import uuid
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import redis
from django.conf import settings
from redis.exceptions import RedisError

from .dispatch import ToolError
from .revision import canonical
from .transaction import atomic_write


def redis_instance():
    # Dedicated logical database: Plane's clear_cache command flushes the cache database (0).
    parts = urlsplit(settings.REDIS_URL)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "db"]
    query.append(("db", "1"))
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    options = settings.REDIS_SSL_KWARGS if settings.REDIS_SSL and settings.REDIS_URL.startswith("rediss://") else {}
    return redis.Redis.from_url(url, **options)


# Update or release only the lease owned by this call. A slow call must
# never overwrite a replacement lease after Redis expires the first one.
FINISH_LEASE = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] == '' then return redis.call('del', KEYS[1]) end
return redis.call('set', KEYS[1], ARGV[2], 'EX', 86400)
"""


def unavailable():
    return ToolError(
        "idempotency_unavailable", "The write retry store is unavailable; retry later.", 503, retry_after=5
    )


def idempotent(token_id, name, args, write, replay):
    cache_key = (
        "hercules:mcp:idem:" + hashlib.sha256(f"{token_id}|{name}|{args['idempotency_key']}".encode()).hexdigest()
    )
    payload = hashlib.sha256(canonical({k: v for k, v in args.items() if k != "idempotency_key"}).encode()).hexdigest()
    pending = canonical({"state": "pending", "payload": payload, "lease": str(uuid.uuid4())})
    try:
        redis = redis_instance()
        acquired = redis.set(cache_key, pending, nx=True, ex=60)
        prior = None if acquired else redis.get(cache_key)
    except RedisError as exc:
        raise unavailable() from exc
    if not acquired:
        record = json.loads(prior) if prior else {}
        if record and record["payload"] != payload:
            raise ToolError(
                "idempotency_key_reused", "Choose a new key for different arguments.", 409, field="idempotency_key"
            )
        if record.get("state") == "done":
            return {**replay(record["ref"]), "replayed": True}
        raise ToolError(
            "request_in_progress",
            "The first request with this key is still running; retry shortly.",
            409,
            retry_after=2,
        )
    try:
        with atomic_write():
            result, ref = write()
            # Check ownership and Redis health before committing the database write.
            if redis.get(cache_key) not in (pending, pending.encode()):
                raise unavailable()
    except RedisError as exc:
        raise unavailable() from exc
    except Exception:
        try:
            redis.eval(FINISH_LEASE, 1, cache_key, pending, "")
        except RedisError:
            pass
        raise

    try:
        done = canonical({"state": "done", "payload": payload, "ref": ref})
        if not redis.eval(FINISH_LEASE, 1, cache_key, pending, done):
            raise unavailable()
    except RedisError as exc:
        raise unavailable() from exc
    return result
