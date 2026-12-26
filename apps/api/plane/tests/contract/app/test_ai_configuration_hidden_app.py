# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The instance configuration endpoints neither return nor change the settings Hercules removed;
their stored rows stay as they are for Plane."""

from uuid import uuid4

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from plane.db.models import User
from plane.license.models import Instance, InstanceAdmin, InstanceConfiguration
from plane.license.utils.encryption import encrypt_data

PATH = "/api/instances/configurations/"
REMOVED_KEYS = ["LLM_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "GPT_ENGINE", "UNSPLASH_ACCESS_KEY"]
SYNTHETIC_KEY = "sk-w42-synthetic-not-a-key"


def rows(keys):
    return list(InstanceConfiguration.objects.filter(key__in=keys).order_by("key").values())


@pytest.fixture
def admin_client(db):
    instance = Instance.objects.create(
        instance_name="w42",
        instance_id=str(uuid4()),
        current_version="1.5.3",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )
    user = User.objects.create(email="admin.w42@hercules.test", username="admin-w42", is_active=True)
    InstanceAdmin.objects.create(user=user, instance=instance, role=20)
    InstanceConfiguration.objects.create(
        key="LLM_API_KEY", value=encrypt_data(SYNTHETIC_KEY), category="AI", is_encrypted=True
    )
    for key in REMOVED_KEYS[1:]:
        InstanceConfiguration.objects.create(key=key, value=f"stored-{key}", category="AI")
    InstanceConfiguration.objects.create(key="ENABLE_SIGNUP", value="1", category="AUTHENTICATION")
    client = APIClient()
    client.force_authenticate(user=user)
    cache.delete(PATH)
    yield client
    cache.delete(PATH)


@pytest.mark.contract
@pytest.mark.django_db
class TestAIConfigurationHidden:
    def test_get_omits_the_removed_settings(self, admin_client):
        response = admin_client.get(PATH)

        assert response.status_code == status.HTTP_200_OK
        keys = {item["key"] for item in response.data}
        assert "ENABLE_SIGNUP" in keys
        assert not keys & set(REMOVED_KEYS)
        assert SYNTHETIC_KEY not in response.content.decode()

    def test_patch_naming_only_removed_settings_changes_nothing(self, admin_client):
        before = rows(REMOVED_KEYS)

        response = admin_client.patch(PATH, {key: "changed" for key in REMOVED_KEYS}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == []
        assert rows(REMOVED_KEYS) == before

    def test_mixed_patch_updates_only_the_other_settings(self, admin_client):
        before = rows(REMOVED_KEYS)

        response = admin_client.patch(
            PATH, {"LLM_API_KEY": "changed", "UNSPLASH_ACCESS_KEY": "changed", "ENABLE_SIGNUP": "0"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert [item["key"] for item in response.data] == ["ENABLE_SIGNUP"]
        assert InstanceConfiguration.objects.get(key="ENABLE_SIGNUP").value == "0"
        assert rows(REMOVED_KEYS) == before
