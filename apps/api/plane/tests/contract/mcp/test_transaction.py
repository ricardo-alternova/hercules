# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest.mock import Mock

import pytest
from celery import shared_task

from plane.mcp.transaction import atomic_write


@shared_task
def sample_task():
    pass


@pytest.mark.django_db
def test_task_publish_deferred_and_discarded(monkeypatch, django_capture_on_commit_callbacks):
    publish = Mock()
    monkeypatch.setattr("plane.mcp.transaction._apply_async", publish)
    sample_task.delay("outside")
    assert publish.call_count == 1
    with django_capture_on_commit_callbacks(execute=True):
        with atomic_write():
            sample_task.delay("inside")
            assert publish.call_count == 1
        assert publish.call_count == 1
    assert publish.call_count == 2
    with django_capture_on_commit_callbacks(execute=True), pytest.raises(ValueError):
        with atomic_write():
            sample_task.delay("rollback")
            raise ValueError
    assert publish.call_count == 2
