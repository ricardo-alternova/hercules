# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

import pytest
from rest_framework.test import APIClient

from plane.db.models import DeployBoard, Project, ProjectMember


@pytest.fixture
def board(workspace, create_user):
    project = Project.objects.create(name="Published project", identifier="PUB", workspace=workspace)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20, is_active=True)
    return DeployBoard.objects.create(
        entity_name="project", entity_identifier=project.id, project=project, workspace=workspace
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("route", "methods"),
    [
        ("/api/public/anchor/{anchor}/settings/", ("get",)),
        ("/api/public/anchor/{anchor}/issues/", ("get",)),
        ("/auth/spaces/sign-in/", ("post",)),
        ("/api/workspaces/{slug}/projects/{project}/project-deploy-boards/", ("get", "post")),
        ("/api/workspaces/{slug}/projects/{project}/project-deploy-boards/{board}/", ("get", "patch", "delete")),
    ],
)
def test_removed_publishing_routes(session_client, workspace, board, route, methods):
    stored_boards = DeployBoard.all_objects.filter(workspace=workspace).order_by("pk")
    before = list(stored_boards.values())
    url = route.format(anchor=board.anchor, slug=workspace.slug, project=board.project_id, board=board.pk)
    for client in (APIClient(), session_client):
        for method in (*methods, "options", "head"):
            response = getattr(client, method)(url)
            assert response.status_code == 404, (method, url, response.status_code)
            if method != "head":
                assert response.json() == {"error": "Page not found."}
    assert list(stored_boards.values()) == before


@pytest.mark.django_db
def test_projects_keep_publishing_fields(session_client, api_key_client, workspace, board):
    response = session_client.get(f"/api/workspaces/{workspace.slug}/projects/details/")
    assert response.status_code == 200
    project = next(project for project in response.json() if project["id"] == str(board.project_id))
    assert project["anchor"] == board.anchor
    response = api_key_client.get(f"/api/v1/workspaces/{workspace.slug}/projects/")
    assert response.status_code == 200
    project = next(project for project in response.json()["results"] if project["id"] == str(board.project_id))
    assert project["is_deployed"] is True
