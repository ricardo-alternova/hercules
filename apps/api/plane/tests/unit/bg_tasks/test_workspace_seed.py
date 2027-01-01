# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""A new workspace is seeded with one demo project built from plane/seeds/data, owned by a workspace bot."""

import json
from pathlib import Path

import pytest

from plane.bgtasks import workspace_seed_task
from plane.bgtasks.workspace_seed_task import workspace_seed
from plane.db.models import (
    Cycle,
    CycleIssue,
    Issue,
    IssueActivity,
    IssueLabel,
    IssueView,
    Label,
    Module,
    ModuleIssue,
    Page,
    Project,
    ProjectMember,
    State,
    WorkspaceMember,
)

SEEDS = Path(workspace_seed_task.__file__).parents[1] / "seeds" / "data"


def seeds(name):
    return json.loads((SEEDS / f"{name}.json").read_text())


@pytest.mark.unit
@pytest.mark.django_db
def test_seed_builds_the_demo_project(workspace, create_user):
    workspace_seed(workspace.id)

    project = Project.objects.get(workspace=workspace)
    assert project.name == workspace.name
    assert project.identifier == "".join(ch for ch in workspace.name if ch.isalnum())[:5].upper()

    bot = WorkspaceMember.objects.get(workspace=workspace, member__is_bot=True).member
    assert bot.display_name == "Hercules"
    assert ProjectMember.objects.filter(project=project, member=create_user, is_active=True).exists()

    assert sorted(State.objects.filter(project=project).values_list("name", flat=True)) == sorted(
        s["name"] for s in seeds("states")
    )
    assert sorted(Label.objects.filter(project=project).values_list("name", flat=True)) == sorted(
        s["name"] for s in seeds("labels")
    )
    issues = Issue.objects.filter(project=project)
    assert sorted(issues.values_list("name", flat=True)) == sorted(s["name"] for s in seeds("issues"))
    assert sorted(issues.values_list("sequence_id", flat=True)) == list(range(1, len(seeds("issues")) + 1))
    assert IssueActivity.objects.filter(issue__in=issues, verb="created").count() == issues.count()
    assert Cycle.objects.filter(project=project).count() == len(seeds("cycles"))
    assert Module.objects.filter(project=project).count() == len(seeds("modules"))
    assert IssueView.objects.filter(project=project).count() == len(seeds("views"))
    assert Page.objects.filter(project_pages__project=project).count() == len(seeds("pages"))

    assert IssueLabel.objects.filter(issue__project=project).count() == sum(
        len(s.get("labels", [])) for s in seeds("issues")
    )
    assert CycleIssue.objects.filter(issue__project=project).count() == sum(
        1 for s in seeds("issues") if s.get("cycle_id")
    )
    assert ModuleIssue.objects.filter(issue__project=project).count() == sum(
        len(s.get("module_ids", [])) for s in seeds("issues")
    )
    assert all(issue.created_by_id == bot.id for issue in issues)


@pytest.mark.unit
@pytest.mark.django_db
def test_seed_of_a_missing_workspace_raises(db):
    from plane.db.models import Workspace

    with pytest.raises(Workspace.DoesNotExist):
        workspace_seed("00000000-0000-0000-0000-000000000000")
