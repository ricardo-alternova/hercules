# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""A work item's state and parent are written only through ``state_id`` and ``parent_id``.

``IssueCreateSerializer`` uses ``fields = "__all__"``, so the raw ``state`` relation used to be
writable too and won over the ``state_id`` alias.
"""

import pytest
from rest_framework import status

from plane.db.models import Issue, Project, ProjectMember, State


@pytest.fixture(autouse=True)
def _no_background_tasks(mock_celery):
    """The state is saved before any task is dispatched, so the tasks need not run."""


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(name="State project", identifier="ST", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    return project


@pytest.fixture
def todo(project):
    return State.objects.create(
        name="Todo", group="unstarted", default=True, project=project, workspace=project.workspace
    )


@pytest.mark.contract
@pytest.mark.django_db
class TestIssueCreateRawState:
    def test_raw_state_does_not_override_state_id(self, session_client, project, todo):
        done = State.objects.create(name="Done", group="completed", project=project, workspace=project.workspace)

        response = session_client.post(
            f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/issues/",
            {"name": "Member item", "state_id": str(done.id), "state": str(todo.id)},
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert Issue.objects.get(name="Member item").state_id == done.id
