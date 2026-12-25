# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import uuid

import pytest
from jsonschema import Draft202012Validator


@pytest.mark.parametrize(
    "asked,protocol",
    [
        ("2025-11-25", "2025-11-25"),
        ("2025-06-18", "2025-06-18"),
        ("future", "2025-11-25"),
    ],
)
def test_initialize_and_schemas(rpc, asked, protocol):
    assert rpc("initialize", {"protocolVersion": asked}).json()["result"]["protocolVersion"] == protocol
    tools = rpc("tools/list").json()["result"]["tools"]
    assert len({tool["name"] for tool in tools}) == 32
    for tool in tools:
        for name in ("inputSchema", "outputSchema"):
            Draft202012Validator.check_schema(tool[name])


def test_http_and_request_id(api_key_client, rpc):
    url = "/api/v1/mcp/"
    assert api_key_client.get(url).status_code == 405
    notification = api_key_client.post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, format="json")
    assert (notification.status_code, notification.content) == (202, b"")
    assert rpc("ping", HTTP_MCP_PROTOCOL_VERSION="unknown").status_code == 400
    assert rpc("ping", HTTP_ORIGIN="https://different.invalid").status_code == 403
    from rest_framework.test import APIClient

    anonymous = APIClient()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert anonymous.post(url, ping, format="json", HTTP_X_API_KEY="wrong").status_code == 401
    assert anonymous.post(url, ping, format="json").status_code == 401
    assert rpc("ping", HTTP_X_REQUEST_ID="fixture-7")["X-Request-Id"] == "fixture-7"
    uuid.UUID(rpc("ping", HTTP_X_REQUEST_ID="invalid id")["X-Request-Id"])
    invalid = api_key_client.post(url, "{", content_type="application/json")
    assert invalid.json()["error"]["code"] == -32700
    assert rpc("unknown").json()["error"]["code"] == -32601
    assert rpc("tools/call", {"name": "unknown"}).json()["error"]["code"] == -32602


def test_throttle_counts_mcp_once(api_token, rpc, project_scope, item):
    from django.core.cache import cache

    cache.delete(f"api_key:{api_token.token}")
    before = item
    detail = {**project_scope, "id": item["work_item"]["id"]}
    for hit in range(60):
        if hit % 2:
            name = "update_work_item"
            args = {**detail, "revision": before["revision"], "name": f"Update {hit}", "idempotency_key": f"hit-{hit}"}
        else:
            name, args = "get_work_item", detail
        response = rpc("tools/call", {"name": name, "arguments": args})
        assert response.status_code == 200
        assert int(response["X-RateLimit-Remaining"]) == 59 - hit
        assert int(response["X-RateLimit-Reset"]) > 0
        message = response.json()["result"]
        assert not message["isError"], message
        before = message["structuredContent"]
    refused = rpc("ping")
    error = refused.json()["error"]["data"]
    assert refused.status_code == 429
    assert error["code"] == "rate_limited"
    assert int(refused["Retry-After"]) == error["retry_after"] > 0


def test_activity_log_excludes_request_id(rpc, monkeypatch):
    from unittest.mock import Mock

    activity = Mock()
    monkeypatch.setattr("plane.middleware.logger.process_logs.delay", activity)
    response = rpc("tools/call", {"name": "list_projects", "arguments": {}}, HTTP_X_REQUEST_ID="fixture-req-unlogged")
    assert response.json()["result"]["structuredContent"]["error"]["request_id"] == "fixture-req-unlogged"
    assert response["X-Request-Id"] == "fixture-req-unlogged"
    activity.assert_called_once()
    details = activity.call_args.kwargs["log_data"]
    assert "fixture-req-unlogged" not in str(details)
    assert details["path"] == "/api/v1/mcp/"
