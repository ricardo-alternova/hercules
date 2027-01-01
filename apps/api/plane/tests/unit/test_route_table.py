# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Every URL pattern the API serves, pinned: a removed route that comes back or a route added by accident fails here.

After a deliberate route change, regenerate routes.txt in the same commit:
docker compose -f docker-compose-test.yml run --rm --no-deps api-tests python -m plane.tests.unit.test_route_table
"""

from pathlib import Path

from django.urls import URLResolver, get_resolver

SNAPSHOT = Path(__file__).with_name("routes.txt")


def routes(patterns=None, prefix=""):
    for pattern in get_resolver().url_patterns if patterns is None else patterns:
        route = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from routes(pattern.url_patterns, route)
        else:
            yield route


def test_route_table_matches_snapshot():
    actual = sorted(routes())
    expected = SNAPSHOT.read_text().splitlines()
    added = sorted(set(actual) - set(expected))
    missing = sorted(set(expected) - set(actual))
    assert actual == expected, (
        f"routes added: {added}; routes gone: {missing}; update {SNAPSHOT.name} only for a deliberate change"
    )


if __name__ == "__main__":
    import django

    django.setup()
    SNAPSHOT.write_text("".join(f"{route}\n" for route in sorted(routes())))
