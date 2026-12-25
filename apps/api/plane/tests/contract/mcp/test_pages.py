# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64

import pytest

from plane.db.models import Page
from plane.settings.redis import redis_instance


def test_page_content_and_editor_lock(tool, project_scope, page, monkeypatch):
    pk = page["page"]["id"]
    scope = {**project_scope, "page_id": pk, "description_html": "<p>Synthetic</p>"}
    monkeypatch.setattr(
        "plane.mcp.revision.sync_with_external_service",
        lambda _kind, _html: {
            "description_binary": base64.b64encode(b"synthetic-document").decode(),
            "description_json": {"type": "doc", "content": [{"text": "Synthetic"}]},
        },
    )
    updated = tool("update_page", **scope, revision=page["revision"], idempotency_key="update")
    model = Page.objects.get(pk=pk)
    assert model.description_html == "<p>Synthetic</p>"
    assert model.description_json["content"][0]["text"] == "Synthetic"
    assert model.description_binary == b"synthetic-document"
    with redis_instance().pubsub() as subscription:
        subscription.subscribe(f"hocuspocus:{pk}")
        assert subscription.get_message(timeout=5)["type"] == "subscribe"
        refused = tool(
            "update_page",
            ("page_open_in_editor", 409),
            **scope,
            revision=updated["revision"],
            idempotency_key="while-open",
        )
        assert refused["retry_after"] == 30
    assert tool("get_page", **project_scope, page_id=pk)["revision"] == updated["revision"]


@pytest.mark.parametrize("mode", ["offline", "locked", "archived"])
def test_page_content_write_rolls_back(tool, project_scope, page, monkeypatch, mode):
    from django.utils import timezone

    pk = page["page"]["id"]
    model = Page.objects.get(pk=pk)
    if mode == "locked":
        model.is_locked = True
    if mode == "archived":
        model.archived_at = timezone.now()
    model.save()
    monkeypatch.setattr(
        "plane.mcp.revision.sync_with_external_service",
        lambda _kind, _html: ({} if mode == "offline" else {"description_binary": "dGVzdA==", "description_json": {}}),
    )
    current = tool("get_page", **project_scope, page_id=pk)
    expected = ("dependency_unavailable", 503) if mode == "offline" else (f"page_{mode}", 400)
    tool(
        "update_page",
        expected,
        **project_scope,
        page_id=pk,
        revision=current["revision"],
        description_html="<p>Rejected</p>",
        name="Rejected",
        idempotency_key="failure",
    )
    model.refresh_from_db()
    assert model.name == "Synthetic page"
    assert model.description_html != "<p>Rejected</p>"


def test_read_does_not_track_visit(tool, project_scope, page, mock_celery):
    mock_celery.reset_mock()
    tool("get_page", **project_scope, page_id=page["page"]["id"])
    assert not any(
        "page_id" in kwargs or kwargs.get("entity_name") == "page" for _, kwargs in mock_celery.call_args_list
    )
