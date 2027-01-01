# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The work item list's JSON filters: tree evaluation, the field allowlist, the depth limit and legacy conversion."""

import json
from types import SimpleNamespace

import pytest
from rest_framework.exceptions import ValidationError

from plane.db.models import Issue, Label, IssueLabel, Project, ProjectMember, State
from plane.utils.filters import ComplexFilterBackend, IssueFilterSet
from plane.utils.filters.converters import LegacyToRichFiltersConverter

VIEW = SimpleNamespace(filterset_class=IssueFilterSet)


@pytest.fixture
def items(db, workspace, create_user):
    project = Project.objects.create(name="Filters", identifier="FLT", workspace=workspace, created_by=create_user)
    ProjectMember.objects.create(project=project, member=create_user, role=20, is_active=True)
    states = {
        group: State.objects.create(name=group, group=group, project=project, workspace=workspace)
        for group in ("backlog", "started", "completed")
    }
    label = Label.objects.create(name="bug", project=project, workspace=workspace)
    rows = {
        "a": ("urgent", "backlog"),
        "b": ("high", "started"),
        "c": ("low", "started"),
        "d": ("none", "completed"),
    }
    made = {}
    for name, (priority, group) in rows.items():
        made[name] = Issue.objects.create(
            name=name, priority=priority, state=states[group], project=project, workspace=workspace
        )
    IssueLabel.objects.create(issue=made["c"], label=label, project=project, workspace=workspace)
    return SimpleNamespace(project=project, states=states, label=label, issues=made)


def names(items, filter_data, view=VIEW):
    queryset = Issue.issue_objects.filter(project=items.project)
    return set(ComplexFilterBackend().filter_queryset(None, queryset, view, filter_data).values_list("name", flat=True))


def error_code(items, filter_data, view=VIEW):
    with pytest.raises(ValidationError) as raised:
        names(items, filter_data, view)
    return raised.value.detail["code"]


@pytest.mark.unit
@pytest.mark.django_db
class TestComplexFilterBackend:
    def test_leaf_and_in_lookups(self, items):
        assert names(items, {"priority": "urgent"}) == {"a"}
        assert names(items, {"priority__in": "high,low"}) == {"b", "c"}
        assert names(items, {"state_group__in": "started,completed"}) == {"b", "c", "d"}

    def test_and_or_not_compose(self, items):
        started = {"state_group": "started"}
        assert names(items, {"and": [started, {"priority": "high"}]}) == {"b"}
        assert names(items, {"or": [{"priority": "urgent"}, {"priority": "none"}]}) == {"a", "d"}
        assert names(items, {"not": started}) == {"a", "d"}
        assert names(items, {"and": [started, {"not": {"priority": "high"}}]}) == {"c"}

    def test_relation_filter_uses_the_label(self, items):
        assert names(items, {"label_id": str(items.label.id)}) == {"c"}

    def test_json_string_is_parsed(self, items):
        assert names(items, json.dumps({"priority": "low"})) == {"c"}

    def test_empty_filter_keeps_everything(self, items):
        assert names(items, {}) == {"a", "b", "c", "d"}

    def test_rejections(self, items):
        assert error_code(items, {"name": "a"}) == "invalid_filter_field"
        assert error_code(items, "{not json") == "invalid_json"
        assert error_code(items, ["priority"]) == "invalid_filter_type"
        assert (
            error_code(items, {"priority": "urgent"}, SimpleNamespace(filterset_class=None)) == "filtering_not_enabled"
        )

    def test_nesting_deeper_than_the_limit_is_refused(self, items):
        node = {"priority": "urgent"}
        for _ in range(5):
            node = {"not": node}
        assert error_code(items, node) == "max_depth_exceeded"
        assert names(items, {"not": {"not": {"priority": "urgent"}}}) == {"a"}


@pytest.mark.unit
@pytest.mark.django_db
class TestLegacyConversion:
    def test_legacy_filters_become_rich_filters_that_select_the_same_items(self, items):
        rich = LegacyToRichFiltersConverter().convert(
            {"priority": ["high", "low", "bogus"], "state_group": "started", "labels": []}
        )
        assert rich == {"and": [{"priority__in": "high,low"}, {"state_group__exact": "started"}]}
        assert names(items, rich) == {"b", "c"}

    def test_strict_mode_reports_every_invalid_value(self):
        with pytest.raises(ValueError) as raised:
            LegacyToRichFiltersConverter().convert(
                {"priority": ["high", "bogus"], "state": "not-a-uuid", "unknown": "x"}, strict=True
            )
        message = str(raised.value)
        assert "Invalid values for priority: ['bogus']" in message
        assert "Invalid value for state: not-a-uuid" in message
        assert "Unsupported filter key: unknown" in message

    def test_uuid_values_are_validated(self, items):
        state = str(items.states["started"].id)
        assert LegacyToRichFiltersConverter().convert({"state": [state, "nope"]}) == {"state_id__in": state}
        assert LegacyToRichFiltersConverter().convert({"state": ["nope"]}) == {}
