# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The caller's count (entity search) and limit (public work-item search) return at most 100 results; one that is
not a whole number from 1 answers 400."""

import pytest

from plane.db.models import Issue, Project, ProjectMember

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(name="Bounds", identifier="BND", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    for n in range(105):
        Issue.objects.create(name=f"Needle {n}", project=project, workspace=workspace)
    return project


@pytest.mark.parametrize(("count", "expected"), [(3, 3), (100, 100), (1000, 100)])
def test_entity_search_count_is_bounded(count, expected, project, session_client):
    response = session_client.get(
        f"/api/workspaces/{project.workspace.slug}/entity-search/",
        {"query": "Needle", "query_type": "issue", "project_id": str(project.id), "count": count},
    )
    assert response.status_code == 200, response.data
    assert len(response.json()["issue"]) == expected


@pytest.mark.parametrize(("limit", "expected"), [(3, 3), (100, 100), (1000, 100)])
def test_public_work_item_search_limit_is_bounded(limit, expected, project, api_key_client, create_user):
    response = api_key_client.get(
        f"/api/v1/workspaces/{project.workspace.slug}/work-items/search/",
        {"search": "Needle", "limit": limit},
    )
    assert response.status_code == 200, response.data
    assert len(response.json()["issues"]) == expected


@pytest.mark.parametrize("count", ["0", "-1", "x", "2.5", ""])
def test_entity_search_bad_count_is_400(count, project, session_client):
    response = session_client.get(
        f"/api/workspaces/{project.workspace.slug}/entity-search/",
        {"query": "Needle", "query_type": "issue", "project_id": str(project.id), "count": count},
    )
    assert response.status_code == 400, response.data


@pytest.mark.parametrize("limit", ["0", "-1", "x", "2.5", ""])
def test_public_work_item_search_bad_limit_is_400(limit, project, api_key_client):
    response = api_key_client.get(
        f"/api/v1/workspaces/{project.workspace.slug}/work-items/search/",
        {"search": "Needle", "limit": limit},
    )
    assert response.status_code == 400, response.data
