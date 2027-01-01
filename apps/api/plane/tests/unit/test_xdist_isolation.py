# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Under pytest-xdist each worker uses its own cache database, 2 and up, never the MCP idempotency store (1)."""

import os
from urllib.parse import urlsplit

from django.conf import settings


def test_each_worker_has_its_own_cache_database():
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    expected = f"/{int(worker.removeprefix('gw')) + 2}" if worker else urlsplit(os.environ["REDIS_URL"]).path
    assert urlsplit(settings.CACHES["default"]["LOCATION"]).path == expected
    assert settings.REDIS_URL == settings.CACHES["default"]["LOCATION"]
