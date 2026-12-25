# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Generate plane.env from RELEASE BASE TEMPLATE DESTINATION [KEY=VALUE ...]."""
import os
import sys

release, base, src, dst, *extra = sys.argv[1:]
overrides = {
    "APP_RELEASE": release,
    "LISTEN_HTTP_PORT": "8088",
    "LISTEN_HTTPS_PORT": "8443",
    "WEB_URL": base,
    "CORS_ALLOWED_ORIGINS": base,
    "SECRET_KEY": os.environ["SECRET_KEY"],
    "LIVE_SERVER_SECRET_KEY": os.environ["LIVE_SERVER_SECRET_KEY"],
    "AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ID"],
    "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_ACCESS_KEY"],
    "POSTGRES_PASSWORD": os.environ["POSTGRES_PASSWORD"],
    "RABBITMQ_PASSWORD": os.environ["RABBITMQ_PASSWORD"],
}
for arg in extra:
    key, separator, value = arg.partition("=")
    if not separator or key not in {"LISTEN_HTTP_PORT", "LISTEN_HTTPS_PORT", "WEBHOOK_ALLOWED_HOSTS", "AUTHENTICATION_RATE_LIMIT"}:
        sys.exit(f"error: unsupported non-secret override: {key}")
    overrides[key] = value

with open(src, encoding="utf-8") as template, open(dst, "w", encoding="utf-8") as out:
    for line in template:
        key = line.partition("=")[0]
        out.write(f"{key}={overrides[key]}\n" if key in overrides else line)
