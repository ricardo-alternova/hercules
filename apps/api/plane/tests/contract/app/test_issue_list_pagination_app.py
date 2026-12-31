# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Work-item lists: every grouping answers 200, a bad cursor answers 400, label ids keep one order, and the
page flags and totals match the rows.

The cycle and archived lists answered 500 when grouped by created_by, target_date or start_date (the group values
were built without the list's queryset). A previous-page cursor whose value was not the page size, or an offset
past PostgreSQL's integer range, answered 500. label_ids followed the process's string hash seed.
"""

import pytest
from django.utils import timezone

from plane.db.models import Issue, IssueLabel, Label
from plane.tests.contract.app.test_query_counts_app import add_items, lists, project  # noqa: F401

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


def urls(project):  # noqa: F811
    p, _, _ = project
    return {**lists(project), "archive": f"/api/workspaces/{p.workspace.slug}/projects/{p.id}/archived-issues/"}


def label(project, issue, *names):  # noqa: F811
    p, _, _ = project
    for name in names:
        lab, _ = Label.objects.get_or_create(name=name, project=p, workspace=p.workspace)
        IssueLabel.objects.create(issue=issue, label=lab, project=p, workspace=p.workspace)


@pytest.mark.parametrize("endpoint", ["cycle", "archive", "module", "issues"])
@pytest.mark.parametrize("group_by", ["created_by", "target_date", "start_date"])
@pytest.mark.parametrize("sub_group_by", [None, "priority"])
def test_grouped_list_by_date_or_creator(endpoint, group_by, sub_group_by, project, session_client):  # noqa: F811
    add_items(project, 3)
    Issue.objects.filter(name="Item 0").update(archived_at=timezone.now())
    params = {"group_by": group_by, "order_by": "sort_order", "layout": "list"}
    if sub_group_by:
        params.update(sub_group_by=sub_group_by, layout="kanban")
    response = session_client.get(urls(project)[endpoint], params)
    assert response.status_code == 200, response.data
    assert response.json()["total_count"] == (1 if endpoint == "archive" else 2)


@pytest.mark.parametrize("endpoint", ["issues", "cycle"])
@pytest.mark.parametrize(
    "params",
    [
        {"cursor": "0:1:1"},
        {"cursor": "5:1:1", "per_page": 2},
        {"cursor": "2:99999999999999999999:0", "per_page": 2},
        {"cursor": "2:1073741825:0", "per_page": 2},
    ],
)
def test_bad_cursor_is_400(endpoint, params, project, session_client):  # noqa: F811
    add_items(project, 3)
    response = session_client.get(lists(project)[endpoint], {"order_by": "sort_order", **params})
    assert response.status_code == 400, response.data


@pytest.mark.parametrize("endpoint", ["issues", "cycle"])
def test_issued_cursors_still_page(endpoint, project, session_client):  # noqa: F811
    add_items(project, 3)
    url = lists(project)[endpoint]
    first = session_client.get(url, {"order_by": "sort_order", "per_page": 2})
    assert first.status_code == 200
    second = session_client.get(url, {"order_by": "sort_order", "per_page": 2, "cursor": first.json()["next_cursor"]})
    assert second.status_code == 200
    back = session_client.get(url, {"order_by": "sort_order", "per_page": 2, "cursor": second.json()["prev_cursor"]})
    assert back.status_code == 200
    assert [r["id"] for r in back.json()["results"]] == [r["id"] for r in first.json()["results"]]


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "labels__id", "layout": "list"},
        {"group_by": "labels__id", "sub_group_by": "priority", "layout": "kanban"},
        {"group_by": "priority", "sub_group_by": "labels__id", "layout": "kanban"},
    ],
)
def test_label_ids_are_sorted(params, project, session_client):  # noqa: F811
    add_items(project, 1)
    issue = Issue.objects.get(name="Item 0")
    label(project, issue, *[f"L{n}" for n in range(8)])
    response = session_client.get(lists(project)["issues"], {"order_by": "sort_order", **params})
    assert response.status_code == 200, response.data
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "label_ids" in node:
                found.append(node["label_ids"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(response.json()["results"])
    assert found and all(len(ids) == 8 and ids == sorted(ids) for ids in found), found


@pytest.mark.parametrize("endpoint", ["issues", "cycle"])
def test_exactly_one_page_left_has_no_next_page(endpoint, project, session_client):  # noqa: F811
    add_items(project, 4)
    url = lists(project)[endpoint]
    response = session_client.get(url, {"order_by": "sort_order", "per_page": 2, "cursor": "2:1:0"})
    assert response.status_code == 200, response.data
    assert response.json()["count"] == 2
    assert response.json()["next_page_results"] is False
    response = session_client.get(url, {"order_by": "sort_order", "per_page": 2, "cursor": "2:0:0"})
    assert response.json()["next_page_results"] is True


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "labels__id", "layout": "list"},
        {"group_by": "priority", "sub_group_by": "labels__id", "layout": "kanban"},
    ],
)
def test_label_grouped_totals_count_rows(params, project, session_client):  # noqa: F811
    # An item in two labels is one row in each label's group: Item 1 is second under Red and first under Blue, so
    # the three rows are three distinct (item, row number) pairs for two items, as stock Plane counts them
    add_items(project, 2)
    label(project, Issue.objects.get(name="Item 0"), "Red")
    label(project, Issue.objects.get(name="Item 1"), "Red", "Blue")
    response = session_client.get(lists(project)["issues"], {"order_by": "sort_order", **params})
    assert response.status_code == 200, response.data
    body = response.json()
    assert (body["total_count"], body["total_results"], body["count"]) == (3, 3, 3)
    red, blue = (str(Label.objects.get(name=n).id) for n in ("Red", "Blue"))
    if "sub_group_by" in params:
        totals = {k: v["total_results"] for k, v in body["results"]["none"]["results"].items()}
    else:
        totals = {k: v["total_results"] for k, v in body["results"].items()}
    assert (totals[red], totals[blue]) == (2, 1)
