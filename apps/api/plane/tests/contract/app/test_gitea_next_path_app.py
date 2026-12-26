# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from urllib.parse import parse_qs, urlparse

import pytest
from django.test import Client
from django.urls import reverse


EXTERNAL_NEXT_PATH = "https://example.com/board"


@pytest.mark.contract
@pytest.mark.django_db
class TestGiteaErrorRedirectNextPath:
    """Gitea error redirects carry next_path only after it has been validated."""

    def test_callback_state_mismatch(self):
        client = Client()
        session = client.session
        session["host"] = "http://localhost"
        session["state"] = "expected-state"
        session["next_path"] = EXTERNAL_NEXT_PATH
        session.save()

        response = client.get(reverse("gitea-callback"), {"code": "oauth-code", "state": "other-state"})

        assert response.status_code == 302
        assert parse_qs(urlparse(response.url).query)["next_path"] == ["/board"]
