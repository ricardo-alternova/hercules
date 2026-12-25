# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest

from plane.mcp.dispatch import ToolError, map_error


@pytest.mark.parametrize(
    "status,body,code,field",
    [
        (400, {"name": ["Invalid name"], "access": ["Invalid access"]}, "invalid_argument", "name"),
        (400, {"error": "Provide a name"}, "invalid_argument", None),
        (400, {"error_message": "PAGE_LOCKED"}, "page_locked", None),
        (400, {"error_message": "PAGE_ARCHIVED"}, "page_archived", None),
        (401, None, "forbidden", None),
        (403, None, "forbidden", None),
        (404, None, "not_found", None),
        (409, None, "conflict", None),
        (413, None, "too_large", None),
        (500, {"error": "unpublished detail"}, "internal", None),
    ],
)
def test_plane_error_mapping(status, body, code, field):
    with pytest.raises(ToolError) as caught:
        map_error(status, body)
    error = caught.value.body
    assert error["code"] == code
    assert error["http_status"] == status
    assert error.get("field") == field
    assert error["retryable"] == (status == 500)
    assert "unpublished detail" not in error["message"]
