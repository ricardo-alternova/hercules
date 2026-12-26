# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.db import connections
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import Issue, IssueAssignee, IssueLabel, Label, ModuleMember, State
from plane.mcp.revision import revision_value
from plane.mcp.tools import RESOURCES
from plane.tests.factories import ProjectMemberFactory, UserFactory


@pytest.mark.parametrize("kind", ["work_item", "module", "cycle", "view", "page"])
def test_revision_and_stale_write(tool, project_scope, kind):
    original = tool(f"create_{kind}", **project_scope, name="Original", idempotency_key="create")
    pk = original[kind]["id"]
    detail = {**project_scope, ("id" if kind == "work_item" else f"{kind}_id"): pk}
    assert tool(f"get_{kind}", **detail)["revision"] == original["revision"]
    tool(f"update_{kind}", ("revision_required", 428), **detail, idempotency_key="required", name="Invalid write")
    changed = tool(f"update_{kind}", **detail, revision=original["revision"], idempotency_key="fresh", name="New name")
    assert changed["revision"] != original["revision"]
    second = tool(
        f"update_{kind}",
        **detail,
        revision=changed["revision"],
        idempotency_key="reuse-returned-revision",
        name="Second name",
    )
    assert second[kind]["name"] == "Second name"
    assert second["revision"] != changed["revision"]
    stale = tool(
        f"update_{kind}",
        ("stale_revision", 412),
        **detail,
        revision=original["revision"],
        idempotency_key="stale",
        name="Stale change",
    )
    assert stale["current"][kind]["name"] == "Second name"
    assert "current.revision" in stale["message"]


@pytest.mark.parametrize("kind", ["work_item", "module", "cycle", "view", "page"])
def test_timestamp_only_change_keeps_revision(tool, project_scope, kind):
    created = tool(f"create_{kind}", **project_scope, name="Stable", idempotency_key="stable")
    pk = created[kind]["id"]
    detail = {**project_scope, ("id" if kind == "work_item" else f"{kind}_id"): pk}
    model = RESOURCES[kind].model
    model.objects.filter(pk=pk).update(updated_at=timezone.now() + timedelta(hours=1))
    assert tool(f"get_{kind}", **detail)["revision"] == created["revision"]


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


def human_edit(kind, field, row, user):
    """Change one tool-visible field the way a person or Plane itself would, outside MCP."""
    scope = {"project_id": row.project_id, "workspace_id": row.workspace_id} if kind != "page" else {}
    if field in ("assignees", "members"):
        model, key = (IssueAssignee, "issue") if kind == "work_item" else (ModuleMember, "module")
        model.objects.create(**{key: row, ("assignee" if kind == "work_item" else "member"): user}, **scope)
    elif field == "labels":
        label = Label.objects.create(name="Human label", **scope)
        IssueLabel.objects.create(issue=row, label=label, **scope)
    elif field == "state":
        row.state = State.objects.create(name="Human state", group="started", **scope)
    elif field == "parent":
        row.parent = Issue.objects.create(name="Human parent", **scope)
    elif field == "lead":
        row.lead = user
    elif field == "description_binary_sha256":
        row.description_binary = b"human edit"
    elif field in ("rich_filters", "display_filters", "display_properties"):
        setattr(row, field, {"human": "edit"})
    elif field == "access":
        row.access = 1
    elif field == "priority":
        row.priority = "urgent"
    elif field == "status":
        row.status = "completed"
    elif field.endswith("_date"):
        setattr(row, field, "2031-05-05" if kind in ("work_item", "module") else timezone.now() + timedelta(days=30))
    else:
        setattr(row, field, "<p>Human edit</p>" if field == "description_html" else "Human edit")
    if field not in ("assignees", "members", "labels"):
        row.save()


# Fixed here, not read from REVISION_FIELDS, so dropping a field from the revision hash fails a test.
TOOL_VISIBLE_FIELDS = {
    "work_item": (
        "name",
        "description_html",
        "state",
        "priority",
        "assignees",
        "labels",
        "parent",
        "start_date",
        "target_date",
    ),
    "page": ("name", "description_html", "description_binary_sha256", "access"),
    "module": ("name", "description", "start_date", "target_date", "status", "lead", "members"),
    "cycle": ("name", "description", "start_date", "end_date"),
    "view": ("name", "description", "rich_filters", "display_filters", "display_properties"),
}


@pytest.mark.parametrize(
    "kind,field", [(kind, field) for kind, fields in TOOL_VISIBLE_FIELDS.items() for field in fields]
)
def test_human_edit_to_each_revision_field_makes_write_stale(tool, project_scope, workspace, kind, field):
    created = tool(f"create_{kind}", **project_scope, name="Original", idempotency_key="create")
    pk = created[kind]["id"]
    detail = {**project_scope, ("id" if kind == "work_item" else f"{kind}_id"): pk}
    user = UserFactory(email="revision-human@hercules.test")
    ProjectMemberFactory(project_id=project_scope["project_id"], member=user)
    human_edit(kind, field, RESOURCES[kind].model.objects.get(pk=pk), user)
    stale = tool(
        f"update_{kind}",
        ("stale_revision", 412),
        **detail,
        revision=created["revision"],
        idempotency_key="after-human",
        name="Agent write",
    )
    assert stale["current"][kind]["name"] != "Agent write"


def test_list_field_order_does_not_change_revision(tool, project_scope):
    users = [UserFactory(email=f"order-{n}@hercules.test") for n in range(2)]
    for user in users:
        ProjectMemberFactory(project_id=project_scope["project_id"], member=user)
    created = tool("create_work_item", **project_scope, name="Ordered", idempotency_key="ordered")
    issue = Issue.objects.get(pk=created["work_item"]["id"])
    scope = {"project_id": issue.project_id, "workspace_id": issue.workspace_id}
    labels = [Label.objects.create(name=f"Order {n}", **scope) for n in range(2)]
    for user, label in zip(users, labels):
        IssueAssignee.objects.create(issue=issue, assignee=user, **scope)
        IssueLabel.objects.create(issue=issue, label=label, **scope)
    body = tool("get_work_item", **project_scope, id=str(issue.id))
    assert len(body["work_item"]["assignees"]) == len(body["work_item"]["labels"]) == 2
    revisions = set()
    for reverse in (False, True):
        shuffled = dict(body["work_item"])
        for field in ("assignees", "labels"):
            shuffled[field] = sorted(shuffled[field], reverse=reverse)
        revisions.add(revision_value("work_item", shuffled))
    assert revisions == {body["revision"]}
