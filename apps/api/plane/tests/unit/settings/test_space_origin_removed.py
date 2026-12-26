# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Hercules has no Spaces app, so SPACE_BASE_URL no longer makes an origin or host trusted."""

import os
import subprocess
import sys

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.exceptions import PermissionDenied

from plane.authentication.session import BaseSessionAuthentication, allowed_origins
from plane.utils.path_validator import get_allowed_hosts, get_safe_redirect_url

SPACE = "https://space.example.com"


@pytest.fixture
def space_configured():
    allowed_origins.cache_clear()
    with override_settings(
        WEB_URL="https://plane.example.com",
        APP_BASE_URL=None,
        ADMIN_BASE_URL=None,
        LIVE_BASE_URL=None,
        SPACE_BASE_URL=SPACE,
        CORS_ALLOWED_ORIGINS=[],
        CSRF_TRUSTED_ORIGINS=[],
    ):
        yield
    allowed_origins.cache_clear()


@pytest.mark.unit
def test_space_origin_is_refused_for_cookie_writes(space_configured):
    assert SPACE not in allowed_origins()
    request = RequestFactory().post("/api/users/me/", HTTP_ORIGIN=SPACE, HTTP_HOST="plane.example.com")
    with pytest.raises(PermissionDenied):
        BaseSessionAuthentication().enforce_csrf(request)


@pytest.mark.unit
def test_space_host_is_not_a_redirect_target(space_configured):
    assert get_allowed_hosts() == ["plane.example.com"]
    assert get_safe_redirect_url(base_url=SPACE + "/spaces", next_path="/x") == SPACE + "/spaces"


@pytest.mark.unit
def test_space_base_url_is_not_a_cors_origin():
    env = {k: v for k, v in os.environ.items() if k not in ("APP_BASE_URL", "ADMIN_BASE_URL", "LIVE_BASE_URL")}
    env.update(SPACE_BASE_URL=SPACE, WEB_URL="https://plane.example.com", CORS_ALLOWED_ORIGINS="")
    code = "from plane.settings import common as c; print(c.CORS_ALLOWED_ORIGINS, c.CORS_ALLOW_CREDENTIALS)"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "['https://plane.example.com'] True"
