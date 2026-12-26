# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.urls import reverse
from django.utils import timezone

from plane.license.models import Instance, InstanceConfiguration

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def configured_instance(settings):
    settings.SPACE_BASE_URL = "https://space.example.com"
    settings.APP_BASE_URL = "http://app.example.com"
    Instance.objects.create(
        instance_name="Test Instance",
        instance_id="test-space-origin",
        current_version="1.0.0",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )


@pytest.mark.parametrize(
    "name,provider",
    [("github", "GitHub"), ("gitea", "Gitea"), ("google", "Google"), ("gitlab", "GitLab")],
)
def test_oauth_sign_in_lands_on_the_app(client, create_user, name, provider):
    with patch(f"plane.authentication.views.app.{name}.{provider}OAuthProvider") as provider_class:
        provider_class.return_value.get_auth_url.return_value = "https://idp.example.test/authorize"
        provider_class.return_value.authenticate.return_value = create_user

        response = client.get(reverse(f"{name}-initiate"))
        assert response.status_code == 302
        assert response.url == "https://idp.example.test/authorize"
        response = client.get(
            reverse(f"{name}-callback"), {"code": "oauth-code", "state": client.session["state"]}
        )

    assert response.status_code == 302
    assert urlparse(response.url).netloc == "app.example.com"
    assert client.session["_auth_user_id"] == str(create_user.id)


def test_gitlab_initiate_uses_custom_host(client, settings, monkeypatch):
    settings.SKIP_ENV_VAR = True
    monkeypatch.setenv("GITLAB_HOST", "https://git.example.test")
    for key, value in {
        "IS_GITLAB_ENABLED": "1",
        "GITLAB_CLIENT_ID": "test-client",
        "GITLAB_CLIENT_SECRET": "test-client-secret",
    }.items():
        InstanceConfiguration.objects.create(key=key, value=value, category="AUTHENTICATION")

    response = client.get(reverse("gitlab-initiate"))

    assert response.status_code == 302
    location = urlparse(response.url)
    assert (location.scheme, location.netloc, location.path) == ("https", "git.example.test", "/oauth/authorize")
    assert parse_qs(location.query)["redirect_uri"] == ["http://testserver/auth/gitlab/callback/"]


def test_instance_configuration_omits_space_url(api_client):
    response = api_client.get("/api/instances/")

    assert response.status_code == 200
    assert "space_base_url" not in response.json()["config"]
