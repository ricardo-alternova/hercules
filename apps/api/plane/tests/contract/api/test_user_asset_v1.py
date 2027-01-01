# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The v1 avatar and cover uploads (both the client and the server route): what a caller may create, confirm and
delete, and that another user's asset stays out of reach."""

from unittest import mock
from uuid import uuid4

import pytest
from django.conf import settings
from rest_framework import status

from plane.db.models import FileAsset, User

ROUTES = {
    "client": ("/api/v1/assets/user-assets/", "/api/v1/assets/user-assets/{id}/"),
    "server": ("/api/v1/assets/user-assets/server/", "/api/v1/assets/user-assets/{id}/server/"),
}


@pytest.fixture(params=sorted(ROUTES))
def routes(request):
    return ROUTES[request.param]


@pytest.fixture
def storage():
    with mock.patch("plane.api.views.asset.S3Storage", autospec=True) as patched:
        patched.return_value.generate_presigned_post.return_value = {"url": "https://uploads.hercules.test"}
        yield patched


def avatar(owner, **fields):
    asset = FileAsset.objects.create(
        attributes={"name": "a.png", "type": "image/png", "size": 10},
        asset=f"{uuid4().hex}-a.png",
        size=10,
        user=owner,
        entity_type=FileAsset.EntityTypeContext.USER_AVATAR,
        **fields,
    )
    return asset


@pytest.mark.contract
@pytest.mark.django_db
class TestUserAssetV1:
    def test_upload_creates_the_callers_asset_with_a_clamped_size(self, api_key_client, create_user, routes, storage):
        payload = {
            "name": "../me.png",
            "type": "image/png",
            "size": settings.FILE_SIZE_LIMIT * 4,
            "entity_type": "USER_COVER",
        }
        response = api_key_client.post(routes[0], payload, format="json")
        assert response.status_code == status.HTTP_200_OK, response.data
        asset = FileAsset.objects.get(id=response.data["asset_id"])
        assert asset.user_id == create_user.id and asset.entity_type == "USER_COVER"
        assert asset.size == settings.FILE_SIZE_LIMIT and "/" not in asset.attributes["name"]
        assert response.data["upload_data"] == {"url": "https://uploads.hercules.test"}

    @pytest.mark.parametrize(
        "payload, error",
        [
            ({"name": "a.png", "type": "image/png", "entity_type": "WORKSPACE_LOGO"}, "Invalid entity type."),
            ({"name": "a.svg", "type": "image/svg+xml", "entity_type": "USER_AVATAR"}, "Invalid file type."),
        ],
    )
    def test_upload_refuses_other_entities_and_types(self, api_key_client, routes, storage, payload, error):
        response = api_key_client.post(routes[0], payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["error"].startswith(error)
        assert not FileAsset.objects.exists()

    def test_confirm_marks_the_own_asset_uploaded(self, api_key_client, create_user, routes):
        asset = avatar(create_user)
        with mock.patch("plane.api.views.asset.get_asset_object_metadata") as metadata:
            response = api_key_client.patch(
                routes[1].format(id=asset.id), {"attributes": {"name": "b.png"}}, format="json"
            )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        assert asset.is_uploaded is True and asset.attributes == {"name": "b.png"}
        metadata.delay.assert_called_once_with(asset_id=str(asset.id))

    def test_delete_clears_the_profile_reference(self, api_key_client, create_user, routes):
        asset = avatar(create_user, is_uploaded=True)
        User.objects.filter(id=create_user.id).update(avatar_asset_id=asset.id)
        response = api_key_client.delete(routes[1].format(id=asset.id))
        assert response.status_code == status.HTTP_204_NO_CONTENT
        asset.refresh_from_db()
        create_user.refresh_from_db()
        assert asset.is_deleted is True and asset.deleted_at is not None
        assert create_user.avatar_asset_id is None

    def test_another_users_asset_is_not_found(self, api_key_client, routes):
        other = User.objects.create(email=f"o-{uuid4().hex[:8]}@plane.so", username=f"o_{uuid4().hex[:8]}")
        asset = avatar(other)
        url = routes[1].format(id=asset.id)
        with mock.patch("plane.api.views.asset.get_asset_object_metadata"):
            assert api_key_client.patch(url, {}, format="json").status_code == status.HTTP_404_NOT_FOUND
        assert api_key_client.delete(url).status_code == status.HTTP_404_NOT_FOUND
        asset.refresh_from_db()
        assert asset.is_uploaded is False and asset.is_deleted is False
