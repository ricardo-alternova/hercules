# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Every work-item list that computes attachment_count leaves out uploads that never finished.

The v1 lists compute the count without returning it, so their cases read it through a serializer that exposes it.
The relation list computes it and returns none; its case pins that no count is returned.
"""

from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework import serializers

from plane.api.serializers import IssueSerializer

from plane.db.models import (
    Cycle,
    CycleIssue,
    FileAsset,
    Issue,
    IssueAssignee,
    IssueRelation,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
)

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


def with_files(issue):
    for uploaded in (True, False):
        FileAsset.objects.create(
            asset=f"{issue.id}/notes-{uploaded}.txt",
            attributes={"name": "notes.txt", "type": "text/plain", "size": 12},
            entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
            issue=issue,
            project=issue.project,
            workspace=issue.workspace,
            is_uploaded=uploaded,
        )
    return issue


@pytest.fixture
def items(workspace, create_user):
    project = Project.objects.create(
        name="Counts", identifier="CNT", workspace=workspace, cycle_view=True, module_view=True
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)

    def issue(name, **kwargs):
        return Issue.objects.create(name=name, project=project, workspace=workspace, **kwargs)

    parent = issue("Parent")
    item = with_files(issue("With files", parent=parent))
    other = issue("Related")
    IssueRelation.objects.create(
        issue=other, related_issue=item, relation_type="relates_to", project=project, workspace=workspace
    )
    IssueAssignee.objects.create(issue=item, assignee=create_user, project=project, workspace=workspace)
    now = timezone.now()
    cycle = Cycle.objects.create(
        name="Sprint",
        project=project,
        workspace=workspace,
        owned_by=create_user,
        start_date=now,
        end_date=now + timedelta(days=7),
    )
    CycleIssue.objects.create(cycle=cycle, issue=item, project=project, workspace=workspace)
    module = Module.objects.create(name="Launch", project=project, workspace=workspace)
    ModuleIssue.objects.create(module=module, issue=item, project=project, workspace=workspace)
    archived = with_files(issue("Archived", archived_at=now.date()))
    app = f"/api/workspaces/{workspace.slug}"
    v1 = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}"
    return {
        "item": item,
        "archived": archived,
        "cycle": f"{app}/projects/{project.id}/cycles/{cycle.id}/cycle-issues/",
        "module": f"{app}/projects/{project.id}/modules/{module.id}/issues/",
        "relation": f"{app}/projects/{project.id}/issues/{other.id}/issue-relation/",
        "archive": f"{app}/projects/{project.id}/archived-issues/",
        "sub-issue": f"{app}/projects/{project.id}/issues/{parent.id}/sub-issues/",
        "view": f"{app}/issues/",
        "workspace-user": f"{app}/user-issues/{create_user.id}/",
        "v1-issues": f"{v1}/issues/",
        "v1-cycle": f"{v1}/cycles/{cycle.id}/cycle-issues/",
        "v1-module": f"{v1}/modules/{module.id}/module-issues/",
    }


def counts(data, issue_id):
    """attachment_count of every serialized copy of the work item, wherever the list nests it."""
    found = []
    if isinstance(data, dict):
        if str(data.get("id")) == issue_id and "attachment_count" in data:
            found.append(data["attachment_count"])
        for value in data.values():
            found += counts(value, issue_id)
    elif isinstance(data, list):
        for value in data:
            found += counts(value, issue_id)
    return found


class CountingIssueSerializer(IssueSerializer):
    attachment_count = serializers.IntegerField(read_only=True)


@pytest.mark.parametrize("endpoint", ["cycle", "module", "archive", "sub-issue", "view", "workspace-user"])
def test_unfinished_upload_is_not_counted(endpoint, items, session_client):
    issue = items["archived" if endpoint == "archive" else "item"]
    response = session_client.get(items[endpoint])
    assert response.status_code == 200, response.data
    assert counts(response.json(), str(issue.id)) == [1], response.json()


@pytest.mark.parametrize(
    ("endpoint", "module"),
    [("v1-issues", "issue"), ("v1-cycle", "cycle"), ("v1-module", "module")],
)
def test_unfinished_upload_is_not_counted_v1(endpoint, module, items, api_key_client):
    with mock.patch(f"plane.api.views.{module}.IssueSerializer", CountingIssueSerializer):
        response = api_key_client.get(items[endpoint])
    assert response.status_code == 200, response.data
    assert counts(response.json(), str(items["item"].id)) == [1], response.json()


def test_relation_list_returns_no_attachment_count(items, session_client):
    response = session_client.get(items["relation"])
    assert response.status_code == 200, response.data
    assert [i["id"] for i in response.json()["relates_to"]] == [str(items["item"].id)]
    assert "attachment_count" not in response.json()["relates_to"][0]
