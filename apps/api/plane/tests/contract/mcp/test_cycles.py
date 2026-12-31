# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

from datetime import date, timedelta

import pytest

from plane.db.models import Cycle, Project


def day(offset):
    # Far from the project's local today in every zone: a start date equal to it stores the current time.
    return (date.today() + timedelta(days=offset)).isoformat()


def stored(pk):
    return Cycle.objects.values_list("start_date", "end_date").get(pk=pk)


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "Europe/Madrid", "America/New_York", "UTC"])
def test_cycle_plain_dates_match_rest(tool, project_scope, api_key_client, zone):
    Project.objects.filter(pk=project_scope["project_id"]).update(timezone=zone)
    rest_path = f"/api/v1/workspaces/{project_scope['workspace']}/projects/{project_scope['project_id']}/cycles/"
    created = tool(
        "create_cycle",
        **project_scope,
        name="Timezone cycle",
        start_date=day(400),
        end_date=day(401),
        idempotency_key="cycle-dates",
    )
    rest = api_key_client.post(
        rest_path, {"name": "REST cycle", "start_date": day(400), "end_date": day(401)}, format="json"
    )
    assert rest.status_code == 201, rest.content
    assert stored(created["cycle"]["id"]) == stored(rest.json()["id"])

    dates = {"start_date": day(430), "end_date": day(431)}
    tool(
        "update_cycle",
        **project_scope,
        cycle_id=created["cycle"]["id"],
        revision=created["revision"],
        idempotency_key="cycle-dates-update",
        **dates,
    )
    patched = api_key_client.patch(f"{rest_path}{rest.json()['id']}/", dates, format="json")
    assert patched.status_code == 200, patched.content
    assert stored(created["cycle"]["id"]) == stored(rest.json()["id"])
