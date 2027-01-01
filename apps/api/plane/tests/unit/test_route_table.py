# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Every URL pattern the API serves, pinned: a removed route that comes back or a route added by accident fails here.

After a deliberate route change, regenerate routes.txt in the same commit:
docker compose -f docker-compose-test.yml run --rm --no-deps api-tests python -m plane.tests.unit.test_route_table
"""

import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import URLResolver, get_resolver

SNAPSHOT = Path(__file__).with_name("routes.txt")
# Served only with ENABLE_DRF_SPECTACULAR on, a local setting the gate leaves off; the snapshot is the flag-off table.
SCHEMA = "api/schema/"


def routes(patterns=None, prefix=""):
    for pattern in get_resolver().url_patterns if patterns is None else patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from routes(pattern.url_patterns, route)
        else:
            yield route


def snapshot_routes():
    return sorted(route for route in routes() if route != SCHEMA or not settings.ENABLE_DRF_SPECTACULAR)


def test_route_table_matches_snapshot():
    actual = snapshot_routes()
    expected = SNAPSHOT.read_text().splitlines()
    added = sorted(set(actual) - set(expected))
    missing = sorted(set(expected) - set(actual))
    assert actual == expected, (
        f"routes added: {added}; routes gone: {missing}; update {SNAPSHOT.name} only for a deliberate change"
    )


@pytest.mark.parametrize(
    "flag, extra, kept",
    [(True, SCHEMA, False), (False, SCHEMA, True), (True, "api/removed/", True)],
    ids=["schema-with-flag", "schema-without-flag", "removed-route-with-flag"],
)
def test_snapshot_drops_only_the_schema_route_and_only_with_its_flag(monkeypatch, flag, extra, kept):
    monkeypatch.setattr(settings, "ENABLE_DRF_SPECTACULAR", flag)
    served = SNAPSHOT.read_text().splitlines()
    monkeypatch.setattr(sys.modules[__name__], "routes", lambda: iter(served + [extra]))
    assert (extra in snapshot_routes()) is kept


if __name__ == "__main__":
    import django

    django.setup()
    SNAPSHOT.write_text("".join(f"{route}\n" for route in snapshot_routes()))
