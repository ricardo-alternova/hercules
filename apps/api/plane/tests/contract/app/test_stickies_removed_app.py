# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Hercules has no Stickies: the app and v1 sticky endpoints are gone, the home preferences neither
create nor return the stickies widget, and stored stickies and preference rows stay as they are for Plane."""

import uuid

import pytest
from rest_framework import status

from plane.db.models import Sticky, WorkspaceHomePreference


def sticky_rows():
    return list(Sticky.all_objects.order_by("id").values())


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post", "patch", "delete"])
def test_sticky_endpoints_are_not_found(session_client, api_key_client, workspace, create_user, method):
    sticky = Sticky.objects.create(name="kept", workspace=workspace, owner=create_user)
    before = sticky_rows()
    for client, url in (
        (session_client, f"/api/workspaces/{workspace.slug}/stickies/"),
        (session_client, f"/api/workspaces/{workspace.slug}/stickies/{sticky.id}/"),
        (api_key_client, f"/api/v1/workspaces/{workspace.slug}/stickies/"),
        (api_key_client, f"/api/v1/workspaces/{workspace.slug}/stickies/{uuid.uuid4()}/"),
    ):
        response = getattr(client, method)(url, {"name": "x"}, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, (method, url)
    assert sticky_rows() == before


@pytest.mark.django_db
def test_home_preferences_skip_the_stickies_widget(session_client, workspace, create_user):
    url = f"/api/workspaces/{workspace.slug}/home-preferences/"

    response = session_client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert "my_stickies" not in {row["key"] for row in response.data}
    assert not WorkspaceHomePreference.objects.filter(workspace=workspace, key="my_stickies").exists()


@pytest.mark.django_db
def test_stored_stickies_widget_row_is_kept_and_not_returned(session_client, workspace, create_user):
    stored = WorkspaceHomePreference.objects.create(
        workspace=workspace, user=create_user, key="my_stickies", is_enabled=True, sort_order=5
    )
    before = list(WorkspaceHomePreference.objects.filter(id=stored.id).values())

    response = session_client.get(f"/api/workspaces/{workspace.slug}/home-preferences/")

    assert response.status_code == status.HTTP_200_OK
    assert "my_stickies" not in {row["key"] for row in response.data}
    assert list(WorkspaceHomePreference.objects.filter(id=stored.id).values()) == before


@pytest.mark.django_db
def test_stored_stickies_widget_row_cannot_be_patched(session_client, workspace, create_user):
    stored = WorkspaceHomePreference.objects.create(
        workspace=workspace, user=create_user, key="my_stickies", is_enabled=True, sort_order=5
    )
    before = list(WorkspaceHomePreference.objects.filter(id=stored.id).values())

    response = session_client.patch(
        f"/api/workspaces/{workspace.slug}/home-preferences/my_stickies/",
        {"is_enabled": False, "sort_order": 1, "config": {"x": 1}},
        format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data == {"detail": "Preference not found"}
    assert list(WorkspaceHomePreference.objects.filter(id=stored.id).values()) == before
