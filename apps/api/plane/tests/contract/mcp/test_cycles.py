# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

import pytest

from plane.db.models import Cycle, Project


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
        start_date="2027-12-25",
        end_date="2027-12-26",
        idempotency_key="cycle-dates",
    )
    rest = api_key_client.post(
        rest_path, {"name": "REST cycle", "start_date": "2027-12-25", "end_date": "2027-12-26"}, format="json"
    )
    assert rest.status_code == 201, rest.content
    assert stored(created["cycle"]["id"]) == stored(rest.json()["id"])

    dates = {"start_date": "2027-01-01", "end_date": "2027-01-02"}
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
