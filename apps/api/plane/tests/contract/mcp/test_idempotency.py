# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

import hashlib
import json

import pytest
from redis.exceptions import ConnectionError

from plane.db.models import Issue, IssueView
from plane.mcp.dispatch import ToolError
from plane.mcp.idempotency import idempotent, redis_instance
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


def lease_key(token, name, key):
    return "hercules:mcp:idem:" + hashlib.sha256(f"{token}|{name}|{key}".encode()).hexdigest()


def new_issue(project_scope, workspace, name):
    issue = Issue.objects.create(name=name, project_id=project_scope["project_id"], workspace=workspace)
    return {"id": str(issue.id)}, {"type": "work_item", "id": str(issue.id)}


@pytest.mark.django_db
def test_pending_lease_is_short_and_replaced_lease_blocks_commit(project_scope, workspace):
    redis = redis_instance()
    key = lease_key("lease-token", "create_work_item", "swap")
    seen = {}

    def write():
        seen["ttl"] = redis.ttl(key)
        result = new_issue(project_scope, workspace, "Lease swapped")
        redis.set(key, "replacement-lease", ex=60)
        return result

    with pytest.raises(ToolError) as error:
        idempotent("lease-token", "create_work_item", {"idempotency_key": "swap"}, write, None)
    assert error.value.body["code"] == "idempotency_unavailable"
    assert 0 < seen["ttl"] <= 60
    assert not Issue.objects.filter(name="Lease swapped").exists()
    assert redis.get(key) == b"replacement-lease"
    redis.delete(key)


@pytest.mark.django_db
def test_done_record_is_not_written_over_a_replaced_lease(project_scope, workspace, monkeypatch):
    real = redis_instance()
    key = lease_key("lease-token", "create_work_item", "late-swap")

    class SwapAfterCheck:
        def __getattr__(self, name):
            return getattr(real, name)

        def get(self, name):
            value = real.get(name)
            real.set(name, "replacement-lease", ex=60)
            return value

    monkeypatch.setattr("plane.mcp.idempotency.redis_instance", SwapAfterCheck)
    with pytest.raises(ToolError) as error:
        idempotent(
            "lease-token",
            "create_work_item",
            {"idempotency_key": "late-swap"},
            lambda: new_issue(project_scope, workspace, "Late swap"),
            None,
        )
    assert error.value.body["code"] == "idempotency_unavailable"
    assert real.get(key) == b"replacement-lease"
    real.delete(key)


@pytest.mark.django_db
def test_failed_write_releases_the_lease(project_scope, workspace):
    args = {"idempotency_key": "fails-once"}

    def broken():
        raise ValueError("synthetic write failure")

    with pytest.raises(ValueError):
        idempotent("lease-token", "create_work_item", args, broken, None)
    result = idempotent(
        "lease-token", "create_work_item", args, lambda: new_issue(project_scope, workspace, "Retried"), None
    )
    assert Issue.objects.filter(pk=result["id"]).exists()
    redis_instance().delete(lease_key("lease-token", "create_work_item", "fails-once"))
