# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from io import StringIO

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from plane.celery import app
from plane.db.models import Intake, IntakeIssue, Issue, Project, ProjectMember, State


@pytest.fixture
def pending_request(workspace, create_user):
    project = Project.objects.create(name="Request project", identifier="REQ", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    intake = Intake.objects.create(name="Requests", project=project, workspace=workspace, is_default=True)
    triage = State.objects.create(name="Triage", group="triage", project=project, workspace=workspace)
    issue = Issue.all_objects.create(name="Pending request", project=project, workspace=workspace, state=triage)
    return IntakeIssue.objects.create(intake=intake, issue=issue, project=project, workspace=workspace)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("prefix", "path", "methods"),
    [
        ("api", "intakes/", ("get", "post")),
        ("api", "intakes/{intake}/", ("get", "patch", "delete")),
        ("api", "inboxes/", ("get", "post")),
        ("api", "inboxes/{intake}/", ("get", "patch", "delete")),
        ("api", "intake-issues/", ("get", "post")),
        ("api", "intake-issues/{issue}/", ("get", "patch", "delete")),
        ("api", "inbox-issues/", ("get", "post")),
        ("api", "inbox-issues/{issue}/", ("get", "patch", "delete")),
        ("api", "intake-work-items/{issue}/description-versions/", ("get",)),
        ("api", "intake-work-items/{issue}/description-versions/{issue}/", ("get",)),
        ("api", "intake-state/", ("get",)),
        ("api/v1", "intake-issues/", ("get", "post")),
        ("api/v1", "intake-issues/{issue}/", ("get", "patch", "delete")),
    ],
)
def test_removed_intake_routes(session_client, api_key_client, pending_request, prefix, path, methods):
    suffix = path.format(intake=pending_request.intake_id, issue=pending_request.issue_id)
    url = f"/{prefix}/workspaces/{pending_request.workspace.slug}/projects/{pending_request.project_id}/{suffix}"
    authenticated_client = api_key_client if prefix == "api/v1" else session_client
    for client in (authenticated_client, APIClient()):
        for method in (*methods, "head", "options"):
            response = getattr(client, method)(url)
            assert response.status_code == 404, (method, url, response.status_code)
            if method != "head":
                assert response.json() == {"error": "Page not found."}


@pytest.mark.django_db
@pytest.mark.parametrize("prefix", ["api", "api/v1"])
def test_project_update_keeps_intake_read_only(session_client, api_key_client, pending_request, prefix, mock_celery):
    project = pending_request.project
    client = api_key_client if prefix == "api/v1" else session_client
    url = f"/{prefix}/workspaces/{project.workspace.slug}/projects/{project.id}/"
    response = client.patch(url, {"intake_view": True, "inbox_view": True}, format="json")
    assert response.status_code == 200, response.data
    project.refresh_from_db()
    assert project.intake_view is False
    assert response.data["intake_view" if prefix == "api/v1" else "inbox_view"] is False
    assert Intake.objects.filter(project=project).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("prefix", ["api", "api/v1"])
def test_project_create_ignores_intake_flags(session_client, api_key_client, workspace, prefix, mock_celery):
    client = api_key_client if prefix == "api/v1" else session_client
    response = client.post(
        f"/{prefix}/workspaces/{workspace.slug}/projects/",
        {"name": "New project", "identifier": "NEW", "intake_view": True, "inbox_view": True},
        format="json",
    )
    assert response.status_code == 201, response.data
    project = Project.objects.get(pk=response.data["id"])
    assert project.intake_view is False
    assert not Intake.objects.filter(project=project).exists()


@pytest.mark.django_db
def test_stored_pending_request_stays_hidden(session_client, pending_request):
    project = pending_request.project
    issue = pending_request.issue
    requests = IntakeIssue.all_objects.filter(pk=pending_request.pk)
    issues = Issue.all_objects.filter(pk=issue.pk)
    before_request = requests.values().get()
    before_issue = issues.values().get()

    response = session_client.get(f"/api/workspaces/{project.workspace.slug}/projects/{project.id}/v2/issues/")

    assert response.status_code == 200
    assert all(str(row["id"]) != str(issue.id) for row in response.data["results"])
    assert requests.values().get() == before_request
    assert issues.values().get() == before_issue


def test_beat_does_not_schedule_intake_unsnooze():
    assert all(
        not entry["task"].endswith(".unsnooze_expired_intake_issues") for entry in app.conf.beat_schedule.values()
    )


@pytest.mark.django_db
@pytest.mark.parametrize("entities", [None, "intake", "issue,intake"])
def test_search_returns_no_intake_requests(session_client, pending_request, entities):
    params = {"search": "Pending request", "workspace_search": "true"}
    if entities:
        params["entities"] = entities
    response = session_client.get(f"/api/workspaces/{pending_request.workspace.slug}/search/", params)
    assert response.status_code == 200, response.data
    results = response.data["results"]
    assert "intake" not in results
    assert all(row["id"] != pending_request.issue_id for rows in results.values() for row in rows)


@pytest.mark.django_db
def test_create_dummy_data_creates_no_intake(workspace, create_user, monkeypatch):
    answers = {
        "Workspace Name: ": "Dummy",
        "Workspace slug: ": "dummy-data",
        "Your email: ": create_user.email,
        "Enter Member emails (comma separated): ": "",
        "Number of projects to be created: ": "1",
        "Number of issues to be created: ": "10",
        "Number of cycles to be created: ": "2",
        "Number of modules to be created: ": "6",
        "Number of pages to be created: ": "4",
    }
    monkeypatch.setattr("builtins.input", lambda prompt: answers[prompt])
    out = StringIO()

    call_command("create_dummy_data", stdout=out)

    assert "Data is pushed to the queue" in out.getvalue(), out.getvalue()
    project = Project.objects.get(workspace__slug="dummy-data")
    assert project.intake_view is False
    assert not Intake.objects.filter(project=project).exists()
    assert not IntakeIssue.objects.filter(project=project).exists()
    assert Issue.all_objects.filter(project=project).count() == 10
