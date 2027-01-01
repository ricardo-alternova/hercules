# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Under pytest-xdist each worker uses its own cache database, 2 and up, never the MCP idempotency store (1)."""

import os
from urllib.parse import urlsplit

from django.conf import settings
from django_redis import get_redis_connection

from plane.settings.redis import redis_instance


def test_each_worker_has_its_own_cache_database():
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    expected = int(worker.removeprefix("gw")) + 2 if worker else int(urlsplit(os.environ["REDIS_URL"]).path[1:] or 0)
    assert settings.REDIS_URL == settings.CACHES["default"]["LOCATION"]
    # The database each client actually selected on the server, whatever the URL carries.
    for client in (get_redis_connection("default"), redis_instance()):
        assert client.client_info()["db"] == expected
