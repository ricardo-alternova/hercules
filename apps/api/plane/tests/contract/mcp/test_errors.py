# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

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


@pytest.mark.parametrize(
    "change,field,constraint",
    [
        ({"target": "bogus"}, "target", 'must be one of "work_item_attachment", "work_item_image", "page_image"'),
        ({"size": "ten"}, "size", "must be integer"),
        ({"name": "n" * 256}, "name", "at most 255 characters"),
        ({"sha256": "XYZ"}, "sha256", "at least 64 characters"),
    ],
)
def test_schema_refusal_names_the_constraint(tool, project_scope, item, change, field, constraint):
    args = {
        **project_scope,
        "target": "work_item_attachment",
        "target_id": item["work_item"]["id"],
        "name": "fixture.pdf",
        "content_type": "application/pdf",
        "size": 10,
        "sha256": "0" * 64,
        "idempotency_key": "schema",
        **change,
    }
    error = tool("create_upload", ("invalid_argument", 400), **args)
    assert error["field"] == field
    assert error["message"] == f"Check {field}: {constraint}."
    assert len(error["message"]) <= 200 + len(f"Check {field}: .")


def test_unset_live_url_is_not_retryable(tool, project_scope, page, monkeypatch):
    monkeypatch.delenv("HERCULES_LIVE_URL", raising=False)
    error = tool(
        "update_page",
        ("dependency_unavailable", 503),
        **project_scope,
        page_id=page["page"]["id"],
        revision=page["revision"],
        description_html="<p>Needs the live server</p>",
        idempotency_key="no-live-url",
    )
    assert error["retryable"] is False and "retry_after" not in error
    assert "set HERCULES_LIVE_URL" in error["message"]
