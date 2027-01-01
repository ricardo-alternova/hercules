# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The activity rows the work item history shows: state, labels, archive, cycles and modules, and only names from the
work item's own project."""

import json
import time

import pytest

from plane.bgtasks.issue_activities_task import issue_activity
from plane.db.models import Cycle, Issue, IssueActivity, Label, Project, ProjectMember, State


@pytest.fixture
def item(db, workspace, create_user):
    project = Project.objects.create(name="History", identifier="HIS", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    return Issue.objects.create(name="tracked", project=project, workspace=workspace)


def record(item, actor, kind, requested, current):
    issue_activity(
        type=kind,
        requested_data=json.dumps(requested) if requested is not None else None,
        current_instance=json.dumps(current) if current is not None else None,
        issue_id=str(item.id),
        actor_id=str(actor.id),
        project_id=str(item.project_id),
        epoch=int(time.time()),
    )
    return list(
        IssueActivity.objects.filter(issue=item)
        .order_by("field", "comment")
        .values("field", "verb", "old_value", "new_value", "comment", "old_identifier", "new_identifier")
    )


@pytest.mark.unit
@pytest.mark.django_db
class TestIssueActivityRecords:
    def test_state_change_names_both_states(self, item, create_user):
        todo = State.objects.create(name="Todo", group="unstarted", project=item.project, workspace=item.workspace)
        done = State.objects.create(name="Done", group="completed", project=item.project, workspace=item.workspace)
        rows = record(
            item, create_user, "issue.activity.updated", {"state_id": str(done.id)}, {"state_id": str(todo.id)}
        )
        assert [(r["field"], r["old_value"], r["new_value"], r["new_identifier"]) for r in rows] == [
            ("state", "Todo", "Done", done.id)
        ]

    def test_a_state_from_another_project_is_not_named(self, item, create_user, workspace):
        other = Project.objects.create(name="Other", identifier="OTH", workspace=workspace)
        secret = State.objects.create(name="Secret", group="started", project=other, workspace=workspace)
        rows = record(item, create_user, "issue.activity.updated", {"state_id": str(secret.id)}, {"state_id": None})
        assert [(r["old_value"], r["new_value"], r["new_identifier"]) for r in rows] == [(None, None, None)]

    def test_labels_added_and_removed(self, item, create_user):
        keep, gone, new = (
            Label.objects.create(name=name, project=item.project, workspace=item.workspace)
            for name in ("keep", "gone", "new")
        )
        rows = record(
            item,
            create_user,
            "issue.activity.updated",
            {"label_ids": [str(keep.id), str(new.id), "not-a-uuid"]},
            {"label_ids": [str(keep.id), str(gone.id)]},
        )
        assert sorted((r["old_value"], r["new_value"]) for r in rows) == [("", "new"), ("gone", "")]

    @pytest.mark.parametrize(
        "requested, current, expected",
        [
            ({"archived_at": "2026-12-01"}, {"archived_at": None}, ("Actor has archived the issue", "manual_archive")),
            (
                {"archived_at": "2026-12-01", "automation": True},
                {"archived_at": None},
                ("Plane has archived the issue", "archive"),
            ),
            ({"archived_at": None}, {"archived_at": "2026-12-01"}, ("has restored the issue", "restore")),
        ],
    )
    def test_archive_and_restore(self, item, create_user, requested, current, expected):
        rows = record(item, create_user, "issue.activity.updated", requested, current)
        assert [(r["comment"], r["new_value"]) for r in rows] == [expected]

    def test_cycle_added_and_moved(self, item, create_user):
        first = Cycle.objects.create(name="C1", project=item.project, workspace=item.workspace, owned_by=create_user)
        second = Cycle.objects.create(name="C2", project=item.project, workspace=item.workspace, owned_by=create_user)
        created = json.dumps([{"fields": {"cycle": str(first.id), "issue": str(item.id)}}])
        moved = [{"old_cycle_id": str(first.id), "new_cycle_id": str(second.id), "issue_id": str(item.id)}]
        rows = record(
            item,
            create_user,
            "cycle.activity.created",
            {"cycle_id": str(second.id)},
            {"updated_cycle_issues": moved, "created_cycle_issues": created},
        )
        assert sorted((r["verb"], r["old_value"], r["new_value"]) for r in rows) == [
            ("created", "", "C1"),
            ("updated", "C1", "C2"),
        ]

    def test_module_removal(self, item, create_user):
        rows = record(item, create_user, "module.activity.deleted", {"module_id": None}, {"module_name": "Onboarding"})
        assert [(r["field"], r["verb"], r["old_value"], r["comment"]) for r in rows] == [
            ("modules", "deleted", "Onboarding", "removed this issue from Onboarding")
        ]

    def test_unknown_type_and_invalid_project_record_nothing(self, item, create_user):
        assert record(item, create_user, "nothing.activity.created", {}, {}) == []
        issue_activity(
            type="issue.activity.updated",
            requested_data=json.dumps({"priority": "high"}),
            current_instance=json.dumps({"priority": "low"}),
            issue_id=str(item.id),
            actor_id=str(create_user.id),
            project_id="not-a-uuid",
            epoch=int(time.time()),
        )
        assert not IssueActivity.objects.filter(issue=item).exists()
