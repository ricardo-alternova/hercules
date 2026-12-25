# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.exceptions import PermissionDenied

from plane.authentication.session import BaseSessionAuthentication, allowed_origins


def test_hercules_live_url_is_not_a_session_or_cors_origin():
    allowed_origins.cache_clear()
    try:
        with override_settings(
            WEB_URL="https://plane.example.com",
            APP_BASE_URL=None,
            ADMIN_BASE_URL=None,
            SPACE_BASE_URL=None,
            LIVE_BASE_URL=None,
            HERCULES_LIVE_URL="http://live:3000",
            CORS_ALLOWED_ORIGINS=["http://localhost:3000"],
            CSRF_TRUSTED_ORIGINS=[],
        ):
            assert "http://live:3000" not in allowed_origins()
            request = RequestFactory().post(
                "/api/users/me/", HTTP_ORIGIN="http://live:3000", HTTP_HOST="plane.example.com"
            )
            with pytest.raises(PermissionDenied):
                BaseSessionAuthentication().enforce_csrf(request)
    finally:
        allowed_origins.cache_clear()
