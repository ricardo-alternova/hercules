# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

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
    assert len({tool["name"] for tool in tools}) == 38
    assert all(isinstance(tool.get("description"), str) and tool["description"] for tool in tools)
    by_name = {tool["name"]: tool for tool in tools}
    assert "slug" in by_name["list_projects"]["inputSchema"]["properties"]["workspace"]["description"]
    assert "reuse it" in by_name["create_work_item"]["inputSchema"]["properties"]["idempotency_key"]["description"]
    fields = by_name["create_view"]["inputSchema"]["properties"]
    assert set(("rich_filters", "display_filters", "display_properties")) <= set(fields)
    assert "filters" not in fields
    assert fields["rich_filters"]["description"]
    assert by_name["create_module"]["inputSchema"]["properties"]["status"]["enum"] == [
        "backlog",
        "planned",
        "in-progress",
        "paused",
        "completed",
        "cancelled",
    ]
    assert "timezone" in by_name["create_cycle"]["inputSchema"]["properties"]["start_date"]["description"]
    assert "list_workspaces" in by_name
    from plane.mcp import files as mcp_files

    upload = by_name["create_upload"]
    assert "multipart/form-data" in upload["description"]
    assert "upload.expires_in" in upload["description"]
    assert str(mcp_files.UPLOAD_MAX) in upload["description"]
    assert "upload is null" in upload["description"]
    assert f"at most {mcp_files.UPLOAD_MAX}." in upload["inputSchema"]["properties"]["size"]["description"]
    assert "page_image" in upload["inputSchema"]["properties"]["target_id"]["description"]
    assert "PNG, JPEG, WebP or GIF" in upload["inputSchema"]["properties"]["content_type"]["description"]
    assert "Upload form {url, fields, expires_in}" in upload["outputSchema"]["properties"]["upload"]["description"]
    assert "sha256 (null for web uploads)" in upload["outputSchema"]["properties"]["file"]["description"]
    page_html = by_name["create_page"]["inputSchema"]["properties"]["description_html"]["description"]
    assert "inline_html" in page_html and "Embed a work item as its own block: <issue-embed-component" in page_html
    assert 'entity_identifier="<work item UUID>" project_identifier="<project key, e.g. CIN>"' in page_html
    assert "></issue-embed-component>. The work item must be in this workspace." in page_html
    comment_html = by_name["add_comment"]["inputSchema"]["properties"]["comment_html"]["description"]
    assert "Same image rules" in comment_html and "work-item embeds are refused" in comment_html
    assert "not description images" in by_name["list_attachments"]["description"]
    for tool in tools:
        for name in ("inputSchema", "outputSchema"):
            Draft202012Validator.check_schema(tool[name])


def test_http_and_request_id(api_key_client, rpc):
    url = "/api/v1/mcp/"
    assert api_key_client.get(url).status_code == 405
    notification = api_key_client.post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, format="json")
    assert (notification.status_code, notification.content) == (202, b"")
    version = rpc("ping", HTTP_MCP_PROTOCOL_VERSION="unknown")
    assert version.status_code == 400
    assert version.json()["error"]["message"] == "Use MCP-Protocol-Version 2025-11-25 or 2025-06-18."
    assert version.json()["error"]["data"] == {
        "code": "unsupported_version",
        "http_status": 400,
        "retryable": False,
        "request_id": version["X-Request-Id"],
    }
    origin = rpc("ping", HTTP_ORIGIN="https://different.invalid")
    assert origin.status_code == 403
    assert origin.json()["error"]["data"] == {
        "code": "forbidden",
        "http_status": 403,
        "retryable": False,
        "request_id": origin["X-Request-Id"],
    }
    from rest_framework.test import APIClient

    anonymous = APIClient()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    for response in (
        anonymous.post(url, ping, format="json", HTTP_X_API_KEY="wrong"),
        anonymous.post(url, ping, format="json"),
    ):
        assert response.status_code == 401
        assert response.json()["error"]["data"] == {
            "code": "unauthenticated",
            "http_status": 401,
            "retryable": False,
            "request_id": response["X-Request-Id"],
        }
    assert rpc("ping", HTTP_X_REQUEST_ID="fixture-7")["X-Request-Id"] == "fixture-7"
    uuid.UUID(rpc("ping", HTTP_X_REQUEST_ID="invalid id")["X-Request-Id"])
    invalid = api_key_client.post(url, "{", content_type="application/json")
    assert invalid.json()["error"]["code"] == -32700
    assert invalid.json()["error"]["data"]["code"] == "invalid_request"
    assert invalid.json()["error"]["data"]["retryable"] is False
    unknown = rpc("unknown")
    assert unknown.json()["error"]["code"] == -32601
    assert "initialize, ping, tools/list or tools/call" in unknown.json()["error"]["message"]
    assert unknown.json()["error"]["data"]["code"] == "unknown_method"
    bad_tool = rpc("tools/call", {"name": "unknown"})
    assert bad_tool.json()["error"]["code"] == -32602
    assert bad_tool.json()["error"]["data"]["code"] == "unknown_tool"
    assert bad_tool.json()["error"]["data"]["retryable"] is False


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
