# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status

from plane.db.models import AnalyticView, Cycle, Project, ProjectMember


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(
        name="Analytics contract project",
        identifier="ACP",
        workspace=workspace,
        created_by=create_user,
        cycle_view=True,
    )
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20, is_active=True)
    return project


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("route", "methods"),
    [
        ("analytics", ("get",)),
        ("analytic-view", ("get", "post")),
        ("analytic-view/{view_id}", ("get", "patch", "delete")),
        ("saved-analytic-view/{view_id}", ("get",)),
        ("export-analytics", ("post",)),
        ("default-analytics", ("get",)),
        ("project-stats", ("get",)),
        ("advance-analytics", ("get",)),
        ("advance-analytics-stats", ("get",)),
        ("advance-analytics-charts", ("get",)),
        ("projects/{project_id}/advance-analytics", ("get",)),
        ("projects/{project_id}/advance-analytics-stats", ("get",)),
        ("projects/{project_id}/advance-analytics-charts", ("get",)),
    ],
)
def test_removed_analytics_routes(session_client, workspace, project, route, methods):
    stored = AnalyticView.objects.create(workspace=workspace, name="Saved", query={})
    before = list(AnalyticView.all_objects.filter(workspace=workspace).values())
    path = route.format(view_id=stored.id, project_id=project.id)
    url = f"/api/workspaces/{workspace.slug}/{path}/"
    methods = (*methods, "options")
    if "get" in methods:
        methods = (*methods, "head")
    for method in methods:
        response = getattr(session_client, method)(url, {"name": "Changed"}, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, (method, url)
        if method != "head":
            assert response.json() == {"error": "Page not found."}
    assert list(AnalyticView.all_objects.filter(workspace=workspace).values()) == before


@pytest.mark.django_db
def test_cycle_analytics_remains_available(session_client, workspace, project, create_user):
    start = timezone.now()
    cycle = Cycle.objects.create(
        name="Kept cycle",
        workspace=workspace,
        project=project,
        owned_by=create_user,
        start_date=start,
        end_date=start + timedelta(days=7),
    )
    url = f"/api/workspaces/{workspace.slug}/projects/{project.id}/cycles/{cycle.id}/analytics/"
    assert session_client.get(url).status_code == status.HTTP_200_OK
