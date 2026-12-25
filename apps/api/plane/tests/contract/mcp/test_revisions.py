# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connections
from rest_framework.test import APIClient

from plane.db.models import Issue


@pytest.mark.parametrize("kind", ["work_item", "module", "cycle", "view"])
def test_revision_and_stale_write(tool, project_scope, kind):
    original = tool(f"create_{kind}", **project_scope, name="Original", idempotency_key="create")
    pk = original[kind]["id"]
    detail = {**project_scope, ("id" if kind == "work_item" else f"{kind}_id"): pk}
    assert tool(f"get_{kind}", **detail)["revision"] == original["revision"]
    tool(f"update_{kind}", ("revision_required", 428), **detail, idempotency_key="required", name="Invalid write")
    changed = tool(f"update_{kind}", **detail, revision=original["revision"], idempotency_key="fresh", name="New name")
    assert changed["revision"] != original["revision"]
    stale = tool(
        f"update_{kind}",
        ("stale_revision", 412),
        **detail,
        revision=original["revision"],
        idempotency_key="stale",
        name="Stale change",
    )
    assert stale["current"][kind]["name"] == "New name"


def test_human_and_bulk_edits_change_revision(tool, project_scope, item):
    pk = item["work_item"]["id"]
    issue = Issue.objects.get(pk=pk)
    issue.name = "Human edit"
    issue.save()
    args = {**project_scope, "id": pk, "name": "Agent update"}
    error = tool(
        "update_work_item", ("stale_revision", 412), **args, idempotency_key="human", revision=item["revision"]
    )
    assert error["current"]["work_item"]["name"] == "Human edit"
    issue.refresh_from_db()
    stamp = issue.updated_at
    Issue.objects.filter(pk=pk).update(priority="urgent")
    issue.refresh_from_db()
    assert issue.updated_at == stamp
    bulk = tool(
        "update_work_item",
        ("stale_revision", 412),
        **args,
        idempotency_key="bulk",
        revision=error["current"]["revision"],
    )
    assert bulk["current"]["work_item"]["priority"] == "urgent"


@pytest.mark.django_db(transaction=True)
def test_two_writers_using_same_revision(api_token, project_scope, item):
    barrier = Barrier(2)

    def update(index):
        try:
            client = APIClient()
            barrier.wait(timeout=10)
            response = client.post(
                "/api/v1/mcp/",
                {
                    "jsonrpc": "2.0",
                    "id": index,
                    "method": "tools/call",
                    "params": {
                        "name": "update_work_item",
                        "arguments": {
                            **project_scope,
                            "id": item["work_item"]["id"],
                            "revision": item["revision"],
                            "idempotency_key": f"parallel-{index}",
                            "name": f"Writer {index}",
                        },
                    },
                },
                format="json",
                HTTP_X_API_KEY=api_token.token,
            )
            body = response.json()["result"]
            return body["structuredContent"]["error"]["code"] if body["isError"] else "ok"
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(update, (1, 2))) == ["ok", "stale_revision"]
