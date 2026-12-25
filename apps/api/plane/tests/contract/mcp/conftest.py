# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import uuid

import pytest

from plane.tests.factories import ProjectFactory, ProjectMemberFactory


@pytest.fixture
def api_token(api_token):
    # Plane's shared fixture uses a constant token. MCP tests share real Redis.
    api_token.token = f"mcp-test-{uuid.uuid4()}"
    api_token.save(update_fields=["token"])
    return api_token


@pytest.fixture
def project_scope(workspace, create_user, mock_celery):
    project = ProjectFactory(
        workspace=workspace, identifier="MCP", module_view=True, cycle_view=True, issue_views_view=True
    )
    ProjectMemberFactory(project=project, member=create_user)
    return {"workspace": workspace.slug, "project_id": str(project.id)}


@pytest.fixture
def rpc(api_key_client):
    def send(method, params=None, **headers):
        return api_key_client.post(
            "/api/v1/mcp/",
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            format="json",
            **headers,
        )

    return send


@pytest.fixture
def tool(rpc):
    def run(tool_name, expected=None, **args):
        result = rpc("tools/call", {"name": tool_name, "arguments": args}).json()["result"]
        body = result["structuredContent"]
        if expected:
            assert result["isError"], body
            assert (body["error"]["code"], body["error"]["http_status"]) == expected, body
            return body["error"]
        assert not result["isError"], body
        return body

    return run


@pytest.fixture
def item(tool, project_scope):
    return tool("create_work_item", **project_scope, name="Synthetic item", idempotency_key="item")


@pytest.fixture
def page(tool, project_scope):
    return tool("create_page", **project_scope, name="Synthetic page", idempotency_key="page")
