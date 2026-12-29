# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""A failed attachment upload: Retry re-signs the same record, Remove of a pending record leaves no activity."""

from unittest import mock
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from plane.db.models import FileAsset, Issue, Project, ProjectMember, User, WorkspaceMember

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

FILE = {"name": "notes.txt", "type": "text/plain", "size": 12}


@pytest.fixture(autouse=True)
def storage():
    field_storage = mock.MagicMock()
    field_storage.generate_filename.side_effect = lambda name: name
    field_storage.url.return_value = "http://testserver/notes.txt"
    with (
        mock.patch.object(FileAsset._meta.get_field("asset"), "storage", field_storage),
        mock.patch("plane.app.views.issue.attachment.base_host", return_value="http://testserver"),
        mock.patch("plane.app.views.issue.attachment.S3Storage") as s3,
        mock.patch("plane.app.views.issue.attachment.issue_activity") as activity,
        mock.patch("plane.app.views.issue.attachment.get_asset_object_metadata"),
    ):
        s3.return_value.generate_presigned_post.side_effect = lambda **kwargs: {"url": "signed", "fields": kwargs}
        yield s3, activity


@pytest.fixture
def attachments(session_client, workspace, create_user):
    project = Project.objects.create(name="Files", identifier="FILES", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    issue = Issue.objects.create(name="With files", project=project, workspace=workspace)
    return f"/api/assets/v2/workspaces/{workspace.slug}/projects/{project.id}/issues/{issue.id}/attachments/", issue


def test_retry_signs_the_same_record_again(session_client, attachments, storage):
    url, issue = attachments
    first = session_client.post(url, FILE, format="json")
    assert first.status_code == 200, first.data
    asset_id = first.data["asset_id"]

    retry = session_client.post(url, {**FILE, "asset_id": asset_id}, format="json")
    assert retry.status_code == 200, retry.data
    assert retry.data["asset_id"] == asset_id
    assert retry.data["upload_data"]["url"] == "signed"
    assert retry.data["upload_data"]["fields"]["object_name"] == FileAsset.objects.get(pk=asset_id).asset.name
    assert FileAsset.objects.filter(issue_id=issue.id).count() == 1
    assert storage[0].return_value.generate_presigned_post.call_count == 2

    # Uploaded, but the confirmation was lost: nothing to upload again.
    FileAsset.objects.filter(pk=asset_id).update(is_uploaded=True)
    again = session_client.post(url, {**FILE, "asset_id": asset_id}, format="json")
    assert again.status_code == 200, again.data
    assert again.data["upload_data"] is None
    assert FileAsset.objects.filter(issue_id=issue.id).count() == 1


def test_retry_of_another_users_record_is_404(session_client, attachments, workspace):
    url, issue = attachments
    other = User.objects.create(email=f"other-{uuid4().hex[:8]}@example.com", username=uuid4().hex[:12])
    WorkspaceMember.objects.create(workspace=workspace, member=other, role=20)
    ProjectMember.objects.create(project=issue.project, member=other, workspace=workspace, role=20)
    client = APIClient()
    client.force_authenticate(user=other)
    asset_id = client.post(url, FILE, format="json").data["asset_id"]

    retry = session_client.post(url, {**FILE, "asset_id": asset_id}, format="json")
    assert retry.status_code == 404
    assert FileAsset.objects.filter(issue_id=issue.id).count() == 1


def test_removing_a_pending_upload_queues_no_activity(session_client, attachments, storage):
    url, _ = attachments
    activity = storage[1]
    pending = session_client.post(url, FILE, format="json").data["asset_id"]
    assert session_client.delete(f"{url}{pending}/").status_code == 204
    activity.delay.assert_not_called()

    uploaded = session_client.post(url, FILE, format="json").data["asset_id"]
    assert session_client.patch(f"{url}{uploaded}/").status_code == 204
    activity.delay.reset_mock()
    assert session_client.delete(f"{url}{uploaded}/").status_code == 204
    assert [call.kwargs["type"] for call in activity.delay.call_args_list] == ["attachment.activity.deleted"]


def test_unfinished_uploads_are_not_counted_or_listed(session_client, attachments, workspace):
    url, issue = attachments
    uploaded = session_client.post(url, FILE, format="json").data["asset_id"]
    assert session_client.patch(f"{url}{uploaded}/").status_code == 204
    pending = session_client.post(url, FILE, format="json").data["asset_id"]
    assert not FileAsset.objects.get(pk=pending).is_uploaded

    base = f"/api/workspaces/{workspace.slug}/projects/{issue.project_id}"
    with mock.patch("plane.app.views.issue.base.recent_visited_task"):
        detail = session_client.get(f"{base}/issues/{issue.id}/?expand=issue_attachments")
        listed = session_client.get(f"{base}/issues/list/?issues={issue.id}")
        by_identifier = session_client.get(
            f"/api/workspaces/{workspace.slug}/work-items/{issue.project.identifier}-{issue.sequence_id}/"
        )
    assert detail.status_code == 200, detail.data
    assert detail.data["attachment_count"] == 1
    assert [str(a["id"]) for a in detail.data["issue_attachments"]] == [str(uploaded)]
    assert listed.status_code == 200, listed.data
    assert [i["attachment_count"] for i in listed.data] == [1]
    assert by_identifier.status_code == 200, by_identifier.data
    assert by_identifier.data["attachment_count"] == 1
