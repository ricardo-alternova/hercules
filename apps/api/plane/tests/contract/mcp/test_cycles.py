# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import datetime, timezone

from plane.db.models import Cycle, Project


def test_cycle_plain_dates_use_the_project_timezone(tool, project_scope):
    Project.objects.filter(pk=project_scope["project_id"]).update(timezone="America/New_York")
    created = tool(
        "create_cycle",
        **project_scope,
        name="Timezone cycle",
        start_date="2027-12-25",
        end_date="2027-12-26",
        idempotency_key="cycle-dates",
    )
    cycle = Cycle.objects.get(pk=created["cycle"]["id"])
    assert cycle.start_date == datetime(2027, 12, 25, 5, 0, 1, tzinfo=timezone.utc)
    assert cycle.end_date == datetime(2027, 12, 27, 4, 59, 0, tzinfo=timezone.utc)
    updated = tool(
        "update_cycle",
        **project_scope,
        cycle_id=cycle.id,
        revision=created["revision"],
        start_date="2027-01-01",
        end_date="2027-01-02",
        idempotency_key="cycle-dates-update",
    )
    assert updated["cycle"]["start_date"].startswith("2027-01-01T05:00:01")
    assert updated["cycle"]["end_date"].startswith("2027-01-03T04:59:00")
