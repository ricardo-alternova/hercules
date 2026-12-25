# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import base64
import json


def test_cursor_across_insert(tool, project_scope):
    def create(name):
        return tool("create_work_item", **project_scope, name=name, idempotency_key=name)["work_item"]["id"]

    first, second = create("older"), create("newer")
    batch = tool("list_work_items", **project_scope, limit=1)
    assert [row["id"] for row in batch["items"]] == [second]
    create("inserted")
    batch = tool("list_work_items", **project_scope, limit=1, cursor=batch["next_cursor"])
    assert [row["id"] for row in batch["items"]] == [first]
    assert batch["next_cursor"] is None
    foreign = base64.urlsafe_b64encode(json.dumps({"v": 2, "t": "2026-12-25T00:00:00Z", "id": first}).encode()).decode()
    for cursor in ("invalid", foreign):
        tool("list_work_items", ("invalid_cursor", 400), **project_scope, cursor=cursor)
    for limit in (0, 101):
        error = tool("list_work_items", ("invalid_argument", 400), **project_scope, limit=limit)
        assert error["field"] == "limit"


def test_query_applies_before_pagination(tool, project_scope):
    target = tool("create_module", **project_scope, name="Filtered module", idempotency_key="filtered")
    tool("create_module", **project_scope, name="Another module", idempotency_key="other")
    results = tool("list_modules", **project_scope, query="FILTERED", limit=1)
    assert [row["id"] for row in results["items"]] == [target["module"]["id"]]
    assert results["next_cursor"] is None


def test_links_and_lookup_tools(tool, project_scope, item):
    item_id = item["work_item"]["id"]
    sequence = item["work_item"]["sequence_id"]
    workspaces = tool("list_workspaces")
    assert project_scope["workspace"] in {row["slug"] for row in workspaces["items"]}
    by_identifier = tool("get_work_item", workspace=project_scope["workspace"], identifier=f"MCP-{sequence}")
    assert by_identifier["work_item"]["id"] == item_id
    results = tool("search_work_items", **project_scope, query="Synthetic")
    assert [row["id"] for row in results["items"]] == [item_id]
    assert results["items"][0]["url"] == item["url"]
    assert tool("get_me")["user"]["id"]
    assert "items" in tool("list_labels", **project_scope)
    for kind in ("module", "cycle"):
        created = tool(f"create_{kind}", **project_scope, name=kind, idempotency_key=kind)
        scope = {**project_scope, f"{kind}_id": created[kind]["id"]}
        add = f"add_work_items_to_{kind}"
        first = tool(add, **scope, work_item_ids=[item_id], idempotency_key=f"{kind}-add")
        replay = tool(add, **scope, work_item_ids=[item_id], idempotency_key=f"{kind}-add")
        listed = tool(f"list_{kind}_work_items", **scope)
        assert replay["replayed"]
        assert {entry["id"] for entry in first["items"]} == {item_id}
        assert {entry["id"] for entry in replay["items"]} == {item_id}
        assert [entry["id"] for entry in listed["items"]] == [item_id]


def test_app_list_cursor(tool, project_scope):
    for kind in ("page", "view"):
        first = tool(f"create_{kind}", **project_scope, name=f"Old {kind}", idempotency_key="old")
        tool(f"create_{kind}", **project_scope, name=f"New {kind}", idempotency_key="new")
        cursor = tool(f"list_{kind}s", **project_scope, limit=1)["next_cursor"]
        tool(f"create_{kind}", **project_scope, name=f"Inserted {kind}", idempotency_key="inserted")
        tail = tool(f"list_{kind}s", **project_scope, limit=1, cursor=cursor)
        assert [row["id"] for row in tail["items"]] == [first[kind]["id"]]
        assert tail["next_cursor"] is None
