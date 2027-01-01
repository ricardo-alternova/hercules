# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The notification inbox: which notifications each list shows, the read, archive and snooze actions, the unread
counts and mark-all-read, always limited to the caller's own notifications."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework import status

from plane.db.models import Issue, IssueAssignee, Notification, Project, ProjectMember, User

BASE = "/api/workspaces/{slug}/users/notifications/"


@pytest.fixture
def inbox(db, workspace, create_user):
    project = Project.objects.create(name="Inbox", identifier="INB", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    other = User.objects.create(email=f"other-{uuid4().hex[:8]}@plane.so", username=f"other_{uuid4().hex[:8]}")
    assigned = Issue.objects.create(name="assigned", project=project, workspace=workspace)
    IssueAssignee.objects.create(issue=assigned, assignee=create_user, project=project, workspace=workspace)
    plain = Issue.objects.create(name="plain", project=project, workspace=workspace)
    now = timezone.now()

    def note(title, issue=plain, receiver=create_user, **fields):
        return Notification.objects.create(
            workspace=workspace,
            project=project,
            entity_identifier=issue.id,
            entity_name="issue",
            title=title,
            sender=fields.pop("sender", "in_app:issue_activities:updated"),
            receiver=receiver,
            **fields,
        )

    return {
        "unread": note("unread", issue=assigned),
        "read": note("read", read_at=now),
        "archived": note("archived", archived_at=now),
        "mention": note("mention", sender="in_app:issue_activities:mentioned"),
        "foreign": note("foreign", receiver=other),
    }


def titles(client, workspace, **params):
    response = client.get(BASE.format(slug=workspace.slug), params)
    assert response.status_code == status.HTTP_200_OK, response.data
    return {row["title"] for row in response.data}


@pytest.mark.contract
@pytest.mark.django_db
class TestNotificationInbox:
    def test_lists_select_by_state(self, session_client, workspace, inbox):
        assert titles(session_client, workspace) == {"unread", "read"}
        assert titles(session_client, workspace, read="false") == {"unread"}
        assert titles(session_client, workspace, read="true") == {"read"}
        assert titles(session_client, workspace, archived="true") == {"archived"}
        assert titles(session_client, workspace, mentioned="true") == {"mention"}

    def test_type_assigned_keeps_assigned_work_items(self, session_client, workspace, inbox):
        assert titles(session_client, workspace, type="assigned") == {"unread"}

    def test_actions_change_only_the_named_notification(self, session_client, workspace, inbox):
        url = BASE.format(slug=workspace.slug) + f"{inbox['unread'].id}/"
        assert session_client.post(url + "read/").status_code == status.HTTP_200_OK
        inbox["unread"].refresh_from_db()
        assert inbox["unread"].read_at is not None
        assert session_client.delete(url + "read/").status_code == status.HTTP_200_OK
        inbox["unread"].refresh_from_db()
        assert inbox["unread"].read_at is None
        assert session_client.post(url + "archive/").status_code == status.HTTP_200_OK
        inbox["unread"].refresh_from_db()
        assert inbox["unread"].archived_at is not None
        assert session_client.delete(url + "archive/").status_code == status.HTTP_200_OK
        inbox["unread"].refresh_from_db()
        assert inbox["unread"].archived_at is None
        later = (timezone.now() + timedelta(hours=3)).isoformat()
        assert session_client.patch(url, {"snoozed_till": later}, format="json").status_code == status.HTTP_200_OK
        inbox["unread"].refresh_from_db()
        assert inbox["unread"].snoozed_till is not None
        assert inbox["read"].read_at is not None and inbox["read"].archived_at is None

    def test_another_users_notification_cannot_be_changed(self, session_client, workspace, inbox):
        url = BASE.format(slug=workspace.slug) + f"{inbox['foreign'].id}/"
        for response in (
            session_client.post(url + "read/"),
            session_client.post(url + "archive/"),
            session_client.patch(url, {"snoozed_till": None}, format="json"),
        ):
            assert response.status_code == status.HTTP_404_NOT_FOUND
        inbox["foreign"].refresh_from_db()
        assert inbox["foreign"].read_at is None and inbox["foreign"].archived_at is None

    def test_unread_counts_split_mentions(self, session_client, workspace, inbox):
        response = session_client.get(BASE.format(slug=workspace.slug) + "unread/")
        assert response.data == {"total_unread_notifications_count": 1, "mention_unread_notifications_count": 1}

    def test_mark_all_read_touches_only_the_callers_visible_unread(self, session_client, workspace, inbox):
        response = session_client.post(BASE.format(slug=workspace.slug) + "mark-all-read/", {}, format="json")
        assert response.status_code == status.HTTP_200_OK
        read = {n.title for n in Notification.objects.filter(read_at__isnull=False)}
        assert read == {"unread", "read", "mention"}

    def test_outsider_of_the_workspace_is_refused(self, api_client, workspace, inbox):
        stranger = User.objects.create(email=f"s-{uuid4().hex[:8]}@plane.so", username=f"s_{uuid4().hex[:8]}")
        api_client.force_authenticate(user=stranger)
        assert api_client.get(BASE.format(slug=workspace.slug)).status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.contract
@pytest.mark.django_db
def test_notification_preferences_round_trip(session_client, create_user):
    url = "/api/users/me/notification-preferences/"
    assert session_client.get(url).status_code == status.HTTP_200_OK
    response = session_client.patch(url, {"comment": False}, format="json")
    assert response.status_code == status.HTTP_200_OK
    assert session_client.get(url).data["comment"] is False
