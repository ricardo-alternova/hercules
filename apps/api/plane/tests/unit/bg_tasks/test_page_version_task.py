# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page, PageVersion


@pytest.mark.django_db
def test_page_version_records_json_coalesces_saves_and_limits_history(workspace, create_user):
    page = Page.objects.create(workspace=workspace, owned_by=create_user)
    versions = PageVersion.objects.filter(page=page)
    for index in range(22):
        previous = json.dumps({"description_html": page.description_html})
        page.description_html = f"<p>Synthetic version {index}</p>"
        page.description_json = {"type": "doc", "content": [{"type": "paragraph", "text": str(index)}]}
        page.save(update_fields=["description_html", "description_json"])
        track_page_version(page.id, previous, create_user.id)
        latest = versions.latest("last_saved_at")
        assert latest.description_json == page.description_json
        if index == 0:
            first_id = latest.id
        if index == 1:
            assert latest.id == first_id
        if index >= 1:
            versions.filter(pk=latest.pk).update(last_saved_at=timezone.now() - timedelta(hours=1, seconds=-index))
    assert versions.count() == 20
    assert not versions.filter(pk=first_id).exists()
