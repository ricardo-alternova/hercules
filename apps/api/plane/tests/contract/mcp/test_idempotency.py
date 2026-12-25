# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
import json

import pytest
from redis.exceptions import ConnectionError

from plane.db.models import Issue, IssueView
from plane.mcp.idempotency import redis_instance
from plane.mcp.revision import canonical


@pytest.mark.parametrize("kind", ["work_item", "module", "cycle", "view", "page", "comment"])
def test_create_replays_and_payload_conflicts(tool, project_scope, api_token, kind, request):
    name = f"create_{kind}"
    args = {**project_scope, "name": "Idempotent record"}
    if kind == "comment":
        name = "add_comment"
        args = {**project_scope, "id": request.getfixturevalue("item")["work_item"]["id"], "comment_html": "<p>One</p>"}
    before = tool(name, **args, idempotency_key="retry")
    after = tool(name, **args, idempotency_key="retry")
    assert before[kind]["id"] == after[kind]["id"]
    assert after["replayed"]
    change = {"comment_html": "<p>Different</p>"} if kind == "comment" else {"name": "Different"}
    tool(name, ("idempotency_key_reused", 409), **{**args, **change}, idempotency_key="retry")

    key = "hercules:mcp:idem:" + hashlib.sha256(f"{api_token.id}|{name}|retry".encode()).hexdigest()
    redis = redis_instance()
    assert 86300 < redis.ttl(key) <= 86400
    assert set(json.loads(redis.get(key))["ref"]) == {"id", "type"}
    redis.delete(key)
    after_expiry = tool(name, **args, idempotency_key="retry")
    if kind == "view":
        assert before[kind]["id"] != after_expiry[kind]["id"]
    else:
        assert before[kind]["id"] == after_expiry[kind]["id"]


def test_pending_lease_and_unavailable_store(tool, project_scope, api_token, monkeypatch):
    args = {**project_scope, "name": "A pending write"}
    key = "hercules:mcp:idem:" + hashlib.sha256(f"{api_token.id}|create_work_item|pending".encode()).hexdigest()
    redis = redis_instance()
    redis.set(
        key, json.dumps({"state": "pending", "payload": hashlib.sha256(canonical(args).encode()).hexdigest()}), ex=60
    )
    error = tool("create_work_item", ("request_in_progress", 409), **args, idempotency_key="pending")
    assert error["retry_after"] == 2
    redis.delete(key)

    def offline():
        raise ConnectionError("test store unavailable")

    monkeypatch.setattr("plane.mcp.idempotency.redis_instance", offline)
    tool("create_work_item", ("idempotency_unavailable", 503), **args, idempotency_key="unavailable")
    assert not Issue.objects.filter(project_id=project_scope["project_id"]).exists()


def test_clear_cache_keeps_replay_for_saved_views(tool, project_scope):
    from django.core.cache import cache

    args = {**project_scope, "name": "Survives the cache clear"}
    first = tool("create_view", **args, idempotency_key="restart")
    cache.set("mcp-clear-cache-probe", "present")
    cache.clear()
    assert cache.get("mcp-clear-cache-probe") is None
    replay = tool("create_view", **args, idempotency_key="restart")
    assert replay["replayed"]
    assert replay["view"]["id"] == first["view"]["id"]
    assert IssueView.objects.filter(project_id=project_scope["project_id"], name=args["name"]).count() == 1
