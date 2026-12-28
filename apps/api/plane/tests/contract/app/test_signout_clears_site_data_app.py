# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Signing out of the web app tells the browser to clear this origin's storage (SI-6).

Without it, page content cached in IndexedDB and other per-origin storage outlived the session and
reached the next person on the same browser profile.
"""

import pytest
from django.test import Client

from plane.db.models import User


@pytest.mark.contract
@pytest.mark.django_db
class TestSignOutClearsSiteData:
    def test_signed_in_sign_out_clears_storage_and_ends_the_session(self):
        user = User.objects.create(email="si6@example.test", username="si6", is_active=True)
        client = Client()
        client.force_login(user)
        response = client.post("/auth/sign-out/")
        assert response.status_code == 302
        assert response["Clear-Site-Data"] == '"storage"'
        assert "_auth_user_id" not in client.session

    def test_sign_out_without_a_session_still_clears_storage(self):
        response = Client().post("/auth/sign-out/")
        assert response.status_code == 302
        assert response["Clear-Site-Data"] == '"storage"'
