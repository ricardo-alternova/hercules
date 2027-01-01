# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Test Settings"""

import os
from urllib.parse import urlsplit, urlunsplit

from .common import *  # noqa

DEBUG = True

# Send it in a dummy outbox
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

INSTALLED_APPS.append(  # noqa
    "plane.tests"
)

# Under pytest-xdist each worker gets its own cache database (2 and up; 1 is the MCP idempotency store), so throttle
# counters and cache.clear() in one worker never reach another.
worker = os.environ.get("PYTEST_XDIST_WORKER")
if worker and REDIS_URL:  # noqa: F405
    REDIS_URL = urlunsplit(urlsplit(REDIS_URL)._replace(path=f"/{int(worker.removeprefix('gw')) + 2}"))  # noqa: F405
    CACHES["default"]["LOCATION"] = REDIS_URL  # noqa: F405
