# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError
from rest_framework.test import APIClient

from plane.db.models import Issue, Project, ProjectMember, State, User, WorkspaceMember
from plane.mcp.idempotency import idempotent

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture(params=["work_item", "comment"])
def create_endpoint(request, session_client, workspace, create_user, mock_celery):
    project = Project.objects.create(name="Retry project", identifier="RETRY", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    state = State.objects.create(name="Todo", group="unstarted", default=True, project=project, workspace=workspace)
    path = f"/api/workspaces/{workspace.slug}/projects/{project.id}/issues/"
    if request.param == "comment":
        issue = Issue.objects.create(name="Discussion", project=project, workspace=workspace, state=state)
        path += f"{issue.id}/comments/"
        body = {"comment_html": "<p>A comment</p>"}
        changed = {"comment_html": "<p>Another comment</p>"}
    else:
        body = {"name": "A work item", "state_id": str(state.id)}
        changed = {**body, "name": "Another work item"}

    def create(payload, key=None):
        headers = {} if key is None else {"HTTP_IDEMPOTENCY_KEY": key}
        return session_client.post(path, payload, format="json", **headers)

    def create_as(user, payload, key):
        ProjectMember.objects.get_or_create(project=project, member=user, workspace=workspace, defaults={"role": 20})
        client = APIClient()
        client.force_authenticate(user=user)
        return client.post(path, payload, format="json", HTTP_IDEMPOTENCY_KEY=key)

    create.as_user = create_as
    return create, body, changed, request.param, str(create_user.id), path


def test_replay_preserves_result_and_rejects_changed_body(create_endpoint):
    create, body, changed, *_ = create_endpoint
    key = uuid4().hex
    first = create(body, key)
    assert first.status_code == 201, first.data
    replay = create(body, key)
    assert replay.status_code == 201, replay.data
    assert set(replay.data) == set(first.data)
    assert replay.data["id"] == first.data["id"]
    assert replay["Idempotent-Replayed"] == "true"
    conflict = create(changed, key)
    assert conflict.status_code == 409
    assert conflict.data["code"] == "idempotency_key_reused"


def test_no_key_keeps_creating_distinct_records(create_endpoint):
    create, body, *_ = create_endpoint
    first, second = create(body), create(body)
    assert first.status_code == second.status_code == 201
    assert first.data["id"] != second.data["id"]
    assert "Idempotent-Replayed" not in second


def test_invalid_request_releases_key(create_endpoint):
    create, body, *_ = create_endpoint
    key = uuid4().hex
    field = next(iter(body))
    rejected = create({**body, field: None}, key)
    assert rejected.status_code == 400, rejected.data
    accepted = create(body, key)
    assert accepted.status_code == 201, accepted.data


def test_unavailable_redis_only_affects_keyed_requests(create_endpoint, monkeypatch):
    create, body, *_ = create_endpoint

    def unavailable():
        raise ConnectionError("Synthetic Redis failure")

    monkeypatch.setattr("plane.mcp.idempotency.redis_instance", unavailable)
    rejected = create(body, uuid4().hex)
    assert rejected.status_code == 503
    assert rejected.data["code"] == "idempotency_unavailable"
    assert rejected["Retry-After"] == "5"
    assert create(body).status_code == 201


@pytest.mark.django_db(transaction=True)
def test_lease_lost_after_commit_answers_with_the_created_record(create_endpoint, monkeypatch):
    create, body, *_ = create_endpoint
    # The create commits, then recording its key finds the lease gone.
    monkeypatch.setattr("plane.mcp.idempotency.FINISH_LEASE", "return 0")
    response = create(body, uuid4().hex)
    assert response.status_code == 201, response.data
    assert response.data["id"]


def test_key_length_is_bounded(create_endpoint):
    create, body, *_ = create_endpoint
    assert create(body, "x" * 129).status_code == 400


def test_web_scope_does_not_share_mcp_leases(create_endpoint):
    create, body, _, kind, user_id, path = create_endpoint
    key = uuid4().hex
    # Reuse the underlying name and raw ID deliberately so the web prefix is the only difference.
    args = {"path": path, "body": body, "idempotency_key": key}
    idempotent(user_id, f"web_create_{kind}", args, lambda: ({}, {"id": "synthetic"}), None)
    response = create(body, key)
    assert response.status_code == 201, response.data
    assert response.data["id"] != "synthetic"


def test_a_key_shared_by_two_users_never_replays_the_other_users_record(create_endpoint, workspace):
    create, body, *_ = create_endpoint
    other = User.objects.create(email=f"other-{uuid4().hex[:8]}@example.com", username=uuid4().hex[:12])
    WorkspaceMember.objects.create(workspace=workspace, member=other, role=20)
    key = uuid4().hex
    first = create(body, key)
    assert first.status_code == 201, first.data
    theirs = create.as_user(other, body, key)
    assert theirs.status_code == 201, theirs.data
    assert theirs.data["id"] != first.data["id"]
    assert "Idempotent-Replayed" not in theirs
