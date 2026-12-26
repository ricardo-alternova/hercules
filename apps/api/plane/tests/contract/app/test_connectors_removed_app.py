# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Hercules has no third-party connectors besides sign-in: the Unsplash search is gone, the instance
response no longer advertises Slack, the GitHub app or Unsplash, the stored Unsplash key stays as it is,
and new workspaces get no external project cover."""

import json
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework import status

from plane.license.models import Instance, InstanceConfiguration
from plane.utils.instance_config_variables import instance_config_variables

SEEDS = Path(__file__).resolve().parents[3] / "seeds" / "data"


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post"])
def test_unsplash_endpoint_is_not_found(session_client, method):
    response = getattr(session_client, method)("/api/unsplash/", {"query": "cats"})
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_instance_response_drops_connector_flags_and_keeps_the_stored_key(api_client):
    Instance.objects.create(
        instance_name="w43",
        instance_id="w43-instance",
        current_version="1.5.3",
        latest_version="1.5.3",
        last_checked_at=timezone.now(),
    )
    InstanceConfiguration.objects.create(key="UNSPLASH_ACCESS_KEY", value="stored", category="UNSPLASH")
    before = list(InstanceConfiguration.objects.filter(key="UNSPLASH_ACCESS_KEY").values())

    response = api_client.get("/api/instances/")

    assert response.status_code == status.HTTP_200_OK
    for flag in ("has_unsplash_configured", "github_app_name", "slack_client_id"):
        assert flag not in response.data["config"], flag
    assert list(InstanceConfiguration.objects.filter(key="UNSPLASH_ACCESS_KEY").values()) == before


def test_unsplash_key_is_not_in_the_configuration_list():
    assert "UNSPLASH_ACCESS_KEY" not in {item["key"] for item in instance_config_variables}


def test_seed_projects_have_no_external_cover():
    for project in json.loads((SEEDS / "projects.json").read_text()):
        assert not project.get("cover_image"), project.get("name")
