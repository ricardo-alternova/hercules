# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from rest_framework.test import APIClient

from plane.db.models import APIToken
from plane.tests.factories import ProjectMemberFactory, UserFactory, WorkspaceMemberFactory


@pytest.mark.parametrize("role", [5, 15, 20, None])
def test_list_permissions_match_owning_views(tool, project_scope, workspace, role):
    from plane.db.models import Project

    member = UserFactory()
    WorkspaceMemberFactory(workspace=workspace, member=member, role=15)
    pid = project_scope["project_id"]
    slug = workspace.slug
    if role is not None:
        ProjectMemberFactory(project=Project.objects.get(pk=pid), member=member, role=role)
    credential = APIToken.objects.create(user=member, label="synthetic principal")
    mcp = APIClient()
    mcp.credentials(HTTP_X_API_KEY=credential.token)
    session = APIClient()
    session.force_authenticate(user=member)
    for kind in ("work_item", "page", "module", "cycle", "view"):
        tool(f"create_{kind}", **project_scope, name=f"Permission {kind}", idempotency_key=kind)
        app = kind in ("page", "view")
        segment = "work-items" if kind == "work_item" else kind + "s"
        plane = (session if app else mcp).get(f"/api/{'' if app else 'v1/'}workspaces/{slug}/projects/{pid}/{segment}/")
        response = mcp.post(
            "/api/v1/mcp/",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": f"list_{kind}s", "arguments": project_scope},
            },
            format="json",
        ).json()["result"]
        content = response["structuredContent"]
        if plane.status_code == 200:
            assert not response["isError"], content
            rows = plane.json()
            assert {row["id"] for row in content["items"]} == {row["id"] for row in (rows if app else rows["results"])}
        else:
            assert content["error"]["http_status"] == plane.status_code


def test_private_page_is_not_visible_to_another_project_member(project_scope, workspace, tool):
    from plane.db.models import Project

    page = tool("create_page", **project_scope, name="Private page", access=1, idempotency_key="private")["page"]
    user = UserFactory()
    WorkspaceMemberFactory(workspace=workspace, member=user, role=15)
    ProjectMemberFactory(project=Project.objects.get(pk=project_scope["project_id"]), member=user, role=15)
    token = APIToken.objects.create(user=user, label="synthetic principal")
    client = APIClient()
    response = client.post(
        "/api/v1/mcp/",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_page", "arguments": {**project_scope, "page_id": page["id"]}},
        },
        format="json",
        HTTP_X_API_KEY=token.token,
    )
    error = response.json()["result"]["structuredContent"]["error"]
    assert error["code"] == "forbidden"


@pytest.mark.parametrize(
    "readable,expected",
    [
        (True, ("permission_denied", 403)),
        (False, ("not_found", 404)),
    ],
)
def test_write_denial_is_permission_denied_only_when_readable(tool, item, project_scope, workspace, readable, expected):
    from plane.db.models import Project

    project = Project.objects.get(pk=project_scope["project_id"])
    project.guest_view_all_features = readable
    project.save(update_fields=["guest_view_all_features"])
    user = UserFactory()
    WorkspaceMemberFactory(workspace=workspace, member=user, role=15)
    ProjectMemberFactory(project=project, member=user, role=5)
    token = APIToken.objects.create(user=user, label="synthetic restricted viewer")
    client = APIClient()
    response = client.post(
        "/api/v1/mcp/",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "update_work_item",
                "arguments": {
                    **project_scope,
                    "id": item["work_item"]["id"],
                    "revision": item["revision"],
                    "name": "Refused viewer edit",
                    "idempotency_key": "viewer-edit",
                },
            },
        },
        format="json",
        HTTP_X_API_KEY=token.token,
    )
    error = response.json()["result"]["structuredContent"]["error"]
    assert (error["code"], error["http_status"]) == expected
    if readable:
        assert error["message"] == "This agent's role does not allow this action; no change was made."
        assert error["retryable"] is False
    else:
        assert error["message"] == "The resource does not exist or is not visible to this agent."
