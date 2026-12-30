# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Work-item reads run a fixed number of queries however many items, attachments or rows per page there are.

The lists select the page's ids first and annotate only that page: exactly one query carries the per-row annotations,
it is restricted to the page's ids, and no query fetches whole work-item rows.
"""

import re
from datetime import timedelta

import pytest
from django.db import connection
from django.db.models import F
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from plane.db.models import (
    Cycle,
    CycleIssue,
    FileAsset,
    Issue,
    IssueLabel,
    Label,
    Module,
    ModuleIssue,
    Project,
    ProjectMember,
)
from plane.utils.paginator import Cursor, OffsetPaginator

pytestmark = [pytest.mark.contract, pytest.mark.django_db]

# link_count is one of the annotations every list adds per row; its alias marks the annotated query
ANNOTATED = '"link_count"'
WHOLE_ROW = '"issues"."description_html"'


@pytest.fixture
def project(workspace, create_user):
    project = Project.objects.create(
        name="Counts", identifier="QRY", workspace=workspace, cycle_view=True, module_view=True
    )
    ProjectMember.objects.create(project=project, member=create_user, workspace=workspace, role=20)
    now = timezone.now()
    cycle = Cycle.objects.create(
        name="Sprint",
        project=project,
        workspace=workspace,
        owned_by=create_user,
        start_date=now,
        end_date=now + timedelta(days=7),
    )
    module = Module.objects.create(name="Launch", project=project, workspace=workspace)
    return project, cycle, module


def add_items(project, count):
    project, cycle, module = project
    for n in range(count):
        issue = Issue.objects.create(name=f"Item {n}", project=project, workspace=project.workspace)
        CycleIssue.objects.create(cycle=cycle, issue=issue, project=project, workspace=project.workspace)
        ModuleIssue.objects.create(module=module, issue=issue, project=project, workspace=project.workspace)


def add_attachments(issue, count):
    for n in range(count):
        FileAsset.objects.create(
            asset=f"{issue.id}/notes-{n}.txt",
            attributes={"name": f"notes-{n}.txt", "type": "text/plain", "size": 12},
            entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
            issue=issue,
            project=issue.project,
            workspace=issue.workspace,
            is_uploaded=True,
        )


def run(client, url):
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    assert response.status_code == 200, response.data
    return [query["sql"] for query in captured.captured_queries]


def lists(project):
    project, cycle, module = project
    base = f"/api/workspaces/{project.workspace.slug}/projects/{project.id}"
    return {
        "issues": f"{base}/issues/",
        "cycle": f"{base}/cycles/{cycle.id}/cycle-issues/",
        "module": f"{base}/modules/{module.id}/issues/",
    }


@pytest.mark.parametrize("endpoint", ["issues", "cycle", "module"])
@pytest.mark.parametrize(
    "query",
    [
        "order_by=sort_order&layout=list",
        "order_by=-priority&layout=list",
        "order_by=labels__name&layout=list",
        "group_by=state_id&order_by=sort_order&layout=list",
        "group_by=labels__id&order_by=sort_order&layout=list",
        "group_by=priority&sub_group_by=labels__id&order_by=sort_order&layout=kanban",
    ],
)
def test_list_query_count_is_constant(endpoint, query, project, session_client):
    url = lists(project)[endpoint]
    add_items(project, 3)
    small = run(session_client, f"{url}?{query}&cursor=2:0:0&per_page=2")
    add_items(project, 22)
    large = run(session_client, f"{url}?{query}&cursor=20:0:0&per_page=20")
    assert len(large) == len(small), (len(small), len(large))
    # One query carries the per-row annotations, and nothing fetches whole work-item rows
    assert sum(ANNOTATED in sql for sql in large) == 1, [sql for sql in large if ANNOTATED in sql]
    assert [sql for sql in large if WHOLE_ROW in sql and not sql.startswith("SELECT COUNT(")] == []


@pytest.mark.parametrize("endpoint", ["issues", "cycle", "module"])
def test_ungrouped_list_annotates_only_the_page(endpoint, project, session_client):
    add_items(project, 25)
    sqls = run(session_client, f"{lists(project)[endpoint]}?order_by=sort_order&cursor=5:1:0&per_page=5")
    annotated = [sql for sql in sqls if ANNOTATED in sql]
    assert len(annotated) == 1, annotated
    # restricted to the page's ids, not sliced from every row with an outer LIMIT/OFFSET
    outer_slice = re.search(r"LIMIT \d+( OFFSET \d+)?$", annotated[0])
    assert '"issues"."id" IN (' in annotated[0] and not outer_slice, annotated[0]


def test_work_item_detail_query_count_is_constant(project, session_client):
    add_items(project, 1)
    issue = Issue.objects.get(project=project[0])
    url = f"/api/workspaces/{issue.workspace.slug}/work-items/QRY-{issue.sequence_id}/?expand=issue_attachments"
    add_attachments(issue, 1)
    one = run(session_client, url)
    add_attachments(issue, 7)
    eight = run(session_client, url)
    assert len(eight) == len(one), (len(one), len(eight))


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_attachment_list_query_count_is_constant(version, project, session_client):
    add_items(project, 1)
    issue = Issue.objects.get(project=project[0])
    slug = issue.workspace.slug
    url = {
        "v1": f"/api/workspaces/{slug}/projects/{issue.project_id}/issues/{issue.id}/issue-attachments/",
        "v2": f"/api/assets/v2/workspaces/{slug}/projects/{issue.project_id}/issues/{issue.id}/attachments/",
    }[version]
    add_attachments(issue, 1)
    one = run(session_client, url)
    add_attachments(issue, 7)
    eight = run(session_client, url)
    assert len(eight) == len(one), (len(one), len(eight))


def test_cycle_detail_reads_no_work_items(project, session_client):
    project_obj, cycle, _ = project
    url = f"/api/workspaces/{project_obj.workspace.slug}/projects/{project_obj.id}/cycles/{cycle.id}/"
    add_items(project, 1)
    one = run(session_client, url)
    add_items(project, 12)
    many = run(session_client, url)
    assert len(many) == len(one), (len(one), len(many))
    assert [sql for sql in many if WHOLE_ROW in sql] == []


@pytest.mark.parametrize("endpoint", ["issues", "cycle", "module"])
def test_ungrouped_list_pages_ties_by_id(endpoint, project, session_client):
    add_items(project, 7)
    # Same sort key and created_at for every item: only the id orders them
    Issue.objects.filter(project=project[0]).update(sort_order=1000, created_at=timezone.now())
    seen = []
    for page in range(4):
        response = session_client.get(f"{lists(project)[endpoint]}?order_by=sort_order&cursor=2:{page}:0&per_page=2")
        assert response.status_code == 200, response.data
        seen += [row["id"] for row in response.json()["results"]]
    expected = sorted(str(pk) for pk in Issue.objects.filter(project=project[0]).values_list("pk", flat=True))
    assert seen == expected


def label_items(project):
    """Three cycle items in sort order, all labelled A and the second also B: a two-label filter gives it two rows."""
    project, cycle, _ = project
    a, b = (Label.objects.create(name=name, project=project, workspace=project.workspace) for name in "AB")
    items = []
    for n in range(3):
        issue = Issue.objects.create(name=f"Item {n}", project=project, workspace=project.workspace)
        Issue.objects.filter(pk=issue.pk).update(sort_order=1000 * (n + 1))
        CycleIssue.objects.create(cycle=cycle, issue=issue, project=project, workspace=project.workspace)
        for label in (a, b) if n == 1 else (a,):
            IssueLabel.objects.create(issue=issue, label=label, project=project, workspace=project.workspace)
        items.append(str(issue.id))
    return items, f"{a.id},{b.id}"


def test_cycle_list_with_two_labels_returns_the_sliced_rows(project, session_client):
    items, labels = label_items(project)
    pages = []
    for page in range(2):
        response = session_client.get(
            lists(project)["cycle"],
            {"order_by": "sort_order", "labels": labels, "per_page": 2, "cursor": f"2:{page}:0"},
        )
        assert response.status_code == 200, response.data
        body = response.json()
        assert body["count"] == len(body["results"]), body
        pages.append([row["id"] for row in body["results"]])
    # Stock's rows: the joined rows sliced two at a time, the second item once on each page
    assert pages == [items[:2], items[1:]]


def stock_pages(queryset, key, limit):
    ordered = queryset.order_by(F(key).asc(nulls_last=True), "-created_at", "pk")
    rows = [row.pk for row in ordered]
    return [rows[offset : offset + limit] for offset in range(0, len(rows) + limit, limit)]


def paged(queryset, key, limit, pages):
    found = []
    for page in range(pages):
        result = OffsetPaginator(queryset, order_by=key).get_result(limit=limit, cursor=Cursor(limit, page, False))
        rows = [row.pk for row in result.results]
        assert len(result) == len(rows), (len(result), rows)
        found.append(rows)
    return found


def test_page_rows_equal_stock_rows_when_items_have_several_rows(project):
    project_obj, _, module = project
    items, labels = label_items(project)
    other = Module.objects.create(name="Beta", project=project_obj, workspace=project_obj.workspace)
    for issue_id in items:
        ModuleIssue.objects.create(
            module=module, issue_id=issue_id, project=project_obj, workspace=project_obj.workspace
        )
    ModuleIssue.objects.create(module=other, issue_id=items[0], project=project_obj, workspace=project_obj.workspace)
    cases = [
        # a many-valued filter on a list that is not DISTINCT
        (Issue.issue_objects.filter(project=project_obj, labels__in=labels.split(",")), "sort_order"),
        # a DISTINCT list sorted on a many-valued key repeats an item's id
        (Issue.issue_objects.filter(project=project_obj).distinct(), "issue_module__module__name"),
    ]
    for queryset, key in cases:
        expected = stock_pages(queryset, key, 2)
        assert paged(queryset, key, 2, len(expected)) == expected


def test_v1_list_checks_the_next_page_with_a_count(project, api_key_client):
    project_obj, _, _ = project
    add_items(project, 3)
    url = f"/api/v1/workspaces/{project_obj.workspace.slug}/projects/{project_obj.id}/work-items/"
    with CaptureQueriesContext(connection) as captured:
        response = api_key_client.get(url, {"per_page": 2})
    assert response.status_code == 200, response.data
    assert response.json()["next_page_results"] is True
    # the next-page check counts the rows after the page instead of fetching their ids
    assert [q["sql"] for q in captured.captured_queries if 'AS "pk"' in q["sql"]] == []
