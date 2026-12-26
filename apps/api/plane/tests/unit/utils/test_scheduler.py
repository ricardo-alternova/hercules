# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The beat scheduler skips schedule rows whose task is not in this build and writes nothing."""

from datetime import datetime, timezone

import pytest
from django_celery_beat.models import IntervalSchedule, PeriodicTask

from plane.celery import app
from plane.utils.scheduler import RegisteredTaskScheduler


def snapshot():
    return list(PeriodicTask.objects.order_by("name").values())


@pytest.mark.unit
def test_every_beat_task_is_registered():
    app.loader.import_default_modules()
    missing = {entry["task"] for entry in app.conf.beat_schedule.values()} - set(app.tasks.keys())
    assert missing == set()


@pytest.mark.unit
def test_beat_uses_the_registered_task_scheduler():
    assert app.conf.beat_scheduler == "plane.utils.scheduler.RegisteredTaskScheduler"


@pytest.mark.unit
def test_vendor_task_is_gone():
    app.loader.import_default_modules()
    assert "push-instance-metrics" not in app.conf.beat_schedule
    assert not [name for name in app.tasks.keys() if "telemetry" in name]


@pytest.mark.django_db(transaction=True)  # beat closes and commits connections itself
@pytest.mark.parametrize("utc_hour", [2, 6], ids=["02:00-UTC", "06:00-UTC"])
def test_stale_row_is_skipped_and_rows_stay_unchanged(monkeypatch, utc_hour):
    now = datetime(2026, 12, 26, utc_hour, tzinfo=timezone.utc)
    monkeypatch.setattr("django_celery_beat.schedulers.aware_now", lambda: now)
    every_minute = IntervalSchedule.objects.create(every=1, period=IntervalSchedule.MINUTES)
    PeriodicTask.objects.create(
        name="push-instance-metrics",
        task="plane.license.bgtasks.telemetry_metrics.push_instance_metrics",
        interval=every_minute,
    )
    PeriodicTask.objects.create(
        name="registered-api-log-cleanup",
        task="plane.bgtasks.cleanup_task.delete_api_logs",
        interval=every_minute,
    )
    stale_before = PeriodicTask.objects.filter(name="push-instance-metrics").values().get()
    app.loader.import_default_modules()  # as beat does at start
    scheduler = RegisteredTaskScheduler(app=app, lazy=True)
    scheduler.setup_schedule()  # upserts this build's own entries, as stock beat does
    assert PeriodicTask.objects.filter(name="push-instance-metrics").values().get() == stale_before
    before = snapshot()
    names = set(scheduler.all_as_schedule())
    scheduler.sync()
    assert "push-instance-metrics" not in names
    assert "registered-api-log-cleanup" in names
    assert snapshot() == before
