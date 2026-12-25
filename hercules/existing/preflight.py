#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only compatibility check on the Docker host before starting Hercules.
Usage: preflight.py COMPOSE_PROJECT EXPECTED_FILE [IMAGE]
The target needs only its data services running. IMAGE is a trusted local backend.
Exit 0 compatible, 2 refused, 1 usage or tool error."""
from collections import Counter
import hashlib
from pathlib import Path
import re
import subprocess
import sys

WRITERS = ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "migrator")
READ_ONLY = "PGOPTIONS=-c default_transaction_read_only=on"
CONNECTIONS = """SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()
AND pid <> pg_backend_pid() AND backend_type = 'client backend'"""
LEDGER = "SELECT app || ' ' || name FROM django_migrations"
SCHEMA = r"""
SELECT 'col ' || table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable || ' ' || coalesce(column_default, '') FROM information_schema.columns WHERE table_schema = 'public'
UNION ALL SELECT 'con ' || conrelid::regclass || ' ' || contype::text || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace = 'public'::regnamespace
UNION ALL SELECT 'idx ' || tablename || ' ' || regexp_replace(indexdef, '^CREATE (UNIQUE )?INDEX \\S+ ON ', 'CREATE \\1INDEX ON ') FROM pg_indexes WHERE schemaname = 'public'
UNION ALL SELECT 'ext ' || extname || ' ' || extversion FROM pg_extension
UNION ALL SELECT 'trg ' || tgrelid::regclass || ' ' || pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal
UNION ALL SELECT 'fn ' || pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prokind IN ('f', 'p')
UNION ALL SELECT 'view ' || viewname || ' ' || definition FROM pg_views WHERE schemaname = 'public'
ORDER BY 1"""
IMAGE_MIGRATIONS = """
import os
os.environ["DJANGO_SETTINGS_MODULE"] = "plane.settings.production"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/0"
import django
django.setup()
from django.db.migrations.loader import MigrationLoader
loader = MigrationLoader(None, load=False)
loader.load_disk()
for app, name in sorted(loader.disk_migrations):
    print(app, name)
"""


def container_ids(project, service):
    return subprocess.check_output(
        ["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
         "--filter", f"label=com.docker.compose.service={service}"], text=True
    ).split()


def container(project, service):
    ids = container_ids(project, service)
    if len(ids) != 1:
        raise ValueError(f"expected one running {service} in {project}, found {len(ids)}")
    return ids[0]


def psql(db, sql):
    return subprocess.run(
        ["docker", "exec", "-i", "-e", READ_ONLY, db, "psql", "-h", "/var/run/postgresql",
         "-w", "-U", "plane", "-d", "plane", "-XqtA", "-v", "ON_ERROR_STOP=1"],
        input=sql, capture_output=True, text=True
    )


def query(db, sql):
    result = psql(db, sql)
    if result.returncode:
        raise ValueError(result.stderr.strip())
    return result.stdout.rstrip("\n")


def read_only(db):
    probe = psql(db, "UPDATE instances SET instance_name = instance_name WHERE false;")
    if probe.returncode == 0 or "cannot execute UPDATE in a read-only transaction" not in probe.stderr:
        raise ValueError("database did not refuse the read-only probe")


def schema_fingerprint(db):
    schema = query(db, SCHEMA)
    return hashlib.sha256(schema.encode()).hexdigest(), len(schema.splitlines())


def object_keys(listing, bucket):
    prefix = f"/export/{bucket}/"
    folder = None
    keys = set()
    for line in listing.splitlines():
        if line.endswith(":") and line.startswith("/export/"):
            folder = line[len(prefix):-1] if line.startswith(prefix) else None
        elif line == "xl.meta" and folder:
            keys.add(folder)
    return keys


def preflight(project, expected_file, image=None):
    expected = {}
    for line in Path(expected_file).read_text().splitlines():
        if line and not line.startswith("#"):
            kind, value = line.split(" ", 1)
            expected.setdefault(kind, []).append(value)
    refusals = []

    def check(name, ok, detail):
        print(f"{'ok' if ok else 'REFUSED'} {name}: {detail}")
        if not ok:
            refusals.append(name)

    def migration_check(name, observed):
        want = Counter(expected["migration"])
        got = Counter(observed)
        extra, missing = sorted((got - want).elements()), sorted((want - got).elements())
        check(name, not extra and not missing,
              f"{len(observed)} migrations, expected {sum(want.values())}; unknown {extra}; missing {missing}")

    def result():
        if refusals:
            print(f"REFUSED: {', '.join(refusals)}; target is not a compatible Plane v1.5.3 instance; nothing was started")
            return 2
        print("PASS: compatible Plane v1.5.3 instance; no write was made")
        return 0

    if image:
        observed = subprocess.check_output(
            ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "python",
             "--", image, "-c", IMAGE_MIGRATIONS], text=True
        ).splitlines()
        migration_check("image", observed)
        if refusals:
            return result()

    db = container(project, "plane-db")
    read_only(db)
    check("read-only", True, "probe write refused by the server")
    running = [service for service in WRITERS if container_ids(project, service)]
    check("writers", not running, "running: " + " ".join(running) if running else "no application service running")
    others = query(db, CONNECTIONS)
    check("connections", others == "0", f"{others} other client connections")
    major = str(int(query(db, "SHOW server_version_num")) // 10000)
    check("postgres", [major] == expected["postgres"], f"major {major}, expected {expected['postgres'][0]}")
    instance = query(db, "SELECT current_version || ' ' || edition FROM instances").splitlines()
    check("instance", instance == expected["instance"], f"{instance}, expected {expected['instance']}")
    migration_check("migrations", query(db, LEDGER).splitlines())
    fingerprint, items = schema_fingerprint(db)
    check("schema", [fingerprint] == expected["schema"],
          f"fingerprint {fingerprint}, expected {expected['schema'][0]} ({items} items)")

    bucket, = expected["bucket"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+", bucket):
        raise ValueError("invalid bucket name in expected file")
    stores = container_ids(project, "plane-minio")
    if len(stores) == 1:
        listing = subprocess.run(["docker", "exec", stores[0], "ls", "-RA", f"/export/{bucket}"],
                                 capture_output=True, text=True)
        check("bucket", listing.returncode == 0, f"/export/{bucket} " + ("present" if listing.returncode == 0 else "missing"))
        stored = object_keys(listing.stdout, bucket)
        keys = query(db, "SELECT asset FROM file_assets WHERE is_uploaded AND deleted_at IS NULL AND NOT is_deleted").splitlines()
        absent = [key for key in keys if key not in stored]
        check("objects", not absent, f"{len(keys)} uploaded assets, {len(absent)} without an object {absent[:3]}")
    else:
        check("bucket", False, f"expected one running plane-minio in {project}, found {len(stores)}")
    return result()


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit("Usage: preflight.py COMPOSE_PROJECT EXPECTED_FILE [IMAGE]")
    try:
        sys.exit(preflight(*sys.argv[1:]))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
