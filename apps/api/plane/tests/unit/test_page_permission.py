# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Which project role may do what to a project page, one request method at a time."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser

from plane.app.permissions import ROLE, ProjectPagePermission

ADMIN, MEMBER, GUEST = ROLE.ADMIN.value, ROLE.MEMBER.value, ROLE.GUEST.value
ALLOWED = {
    "GET": {ADMIN, MEMBER, GUEST},
    "HEAD": {ADMIN, MEMBER, GUEST},
    "OPTIONS": {ADMIN, MEMBER, GUEST},
    "POST": {ADMIN, MEMBER},
    "PUT": {ADMIN, MEMBER},
    "PATCH": {ADMIN, MEMBER},
    "DELETE": {ADMIN},
    "TRACE": set(),
}


@pytest.mark.unit
@pytest.mark.parametrize("method", sorted(ALLOWED))
@pytest.mark.parametrize("role", [ADMIN, MEMBER, GUEST, 0])
def test_public_page_action_matrix(method, role):
    allowed = ProjectPagePermission()._has_public_page_action_access(SimpleNamespace(method=method), role)
    assert allowed is (role in ALLOWED[method])


@pytest.mark.unit
def test_anonymous_user_is_refused_before_any_lookup():
    request = SimpleNamespace(user=AnonymousUser(), method="GET")
    assert ProjectPagePermission().has_permission(request, SimpleNamespace(kwargs={})) is False
