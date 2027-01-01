# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Test Settings"""

import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.core.exceptions import ImproperlyConfigured

from .common import *  # noqa

DEBUG = True

# Send it in a dummy outbox
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

INSTALLED_APPS.append(  # noqa
    "plane.tests"
)

# Under pytest-xdist each worker gets its own cache database (2 and up; 1 is the MCP idempotency store), so throttle
# counters and cache.clear() in one worker never reach another. redis-py prefers a db query parameter over the path, so
# any is dropped; stock Redis and valkey have databases 0 to 15.
worker = os.environ.get("PYTEST_XDIST_WORKER")
if worker and REDIS_URL:  # noqa: F405
    database = int(worker.removeprefix("gw")) + 2
    if database > 15:
        raise ImproperlyConfigured(
            f"pytest-xdist worker {worker} needs Redis database {database}, but Redis has 0 to 15: "
            "run at most 14 workers"
        )
    parts = urlsplit(REDIS_URL)  # noqa: F405
    query = urlencode([(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "db"])
    REDIS_URL = urlunsplit(parts._replace(path=f"/{database}", query=query))
    CACHES["default"]["LOCATION"] = REDIS_URL  # noqa: F405
