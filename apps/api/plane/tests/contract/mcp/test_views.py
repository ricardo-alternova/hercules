# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from rest_framework.test import APIClient

from plane.db.models import IssueView

RICH = {"and": [{"field": "priority", "operator": "is", "value": "urgent"}]}
UPDATED = {"and": [{"field": "state", "operator": "is_not", "value": "done"}]}


def test_view_rich_filters_are_stored_and_read_by_the_web_view_endpoint(tool, project_scope, create_user):
    created = tool(
        "create_view",
        **project_scope,
        name="Filtered view",
        rich_filters=RICH,
        display_filters={"layout": "kanban"},
        display_properties={"priority": True},
        idempotency_key="view-rich",
    )
    pk = created["view"]["id"]
    assert IssueView.objects.get(pk=pk).rich_filters == RICH
    updated = tool(
        "update_view",
        **project_scope,
        view_id=pk,
        revision=created["revision"],
        rich_filters=UPDATED,
        display_filters={"layout": "list"},
        idempotency_key="view-rich-update",
    )
    assert IssueView.objects.get(pk=pk).rich_filters == UPDATED
    assert updated["view"]["rich_filters"] == UPDATED
    web = APIClient()
    web.force_authenticate(user=create_user)
    path = f"/api/workspaces/{project_scope['workspace']}/projects/{project_scope['project_id']}/views/{pk}/"
    response = web.get(path)
    assert response.status_code == 200
    body = response.json()
    assert body["rich_filters"] == UPDATED
    assert body["display_filters"]["layout"] == "list"
    assert body["display_properties"] == {"priority": True}


def test_view_tool_rejects_the_legacy_filters_field(tool, project_scope):
    tool(
        "create_view",
        ("invalid_argument", 400),
        **project_scope,
        name="Legacy filter view",
        filters={"priority": "urgent"},
        idempotency_key="view-legacy",
    )
