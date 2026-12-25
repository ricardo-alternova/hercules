# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from contextlib import contextmanager
from contextvars import ContextVar

from celery.app.task import Task
from django.db import transaction

_defer = ContextVar("mcp_defer", default=False)
_apply_async = Task.apply_async


def _deferred_apply_async(self, *args, **kwargs):
    if _defer.get() and transaction.get_connection().in_atomic_block:
        transaction.on_commit(lambda: _apply_async(self, *args, **kwargs), robust=True)
        return None
    return _apply_async(self, *args, **kwargs)


Task.apply_async = _deferred_apply_async


@contextmanager
def atomic_write():
    token = _defer.set(True)
    try:
        with transaction.atomic():
            yield
    finally:
        _defer.reset(token)
