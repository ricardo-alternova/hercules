# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Hercules has no AI features: the assistant endpoints are gone, the instance
response no longer advertises an LLM, and stored LLM settings rows stay as they are."""

import pytest
from django.utils import timezone
from rest_framework import status

from plane.db.models import Project
from plane.license.models import Instance, InstanceConfiguration
from plane.utils.instance_config_variables import instance_config_variables

LLM_KEYS = ["LLM_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "GPT_ENGINE"]


@pytest.mark.django_db
@pytest.mark.parametrize("method", ["get", "post"])
def test_ai_assistant_endpoints_are_not_found(session_client, workspace, method):
    project = Project.objects.create(name="AI Project", identifier="AIP", workspace=workspace)
    for url in (
        f"/api/workspaces/{workspace.slug}/ai-assistant/",
        f"/api/workspaces/{workspace.slug}/projects/{project.id}/ai-assistant/",
    ):
        response = getattr(session_client, method)(url, {"prompt": "p", "task": "t"}, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, url


@pytest.mark.django_db
def test_instance_response_has_no_llm_flag_and_stored_rows_are_untouched(api_client):
    Instance.objects.create(
        instance_name="w42",
        instance_id="w42-instance",
        current_version="1.5.3",
        latest_version="1.5.3",
        last_checked_at=timezone.now(),
    )
    for key in LLM_KEYS:
        InstanceConfiguration.objects.create(key=key, value=f"stored-{key}", category="AI")
    before = list(InstanceConfiguration.objects.filter(key__in=LLM_KEYS).order_by("key").values())

    response = api_client.get("/api/instances/")

    assert response.status_code == status.HTTP_200_OK
    assert "has_llm_configured" not in response.data["config"]
    assert list(InstanceConfiguration.objects.filter(key__in=LLM_KEYS).order_by("key").values()) == before


def test_llm_settings_are_not_in_the_configuration_list():
    assert not {item["key"] for item in instance_config_variables} & set(LLM_KEYS)
