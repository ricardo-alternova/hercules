#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only compatibility check on the Docker host before starting Hercules.
Usage: preflight.py COMPOSE_PROJECT EXPECTED_FILE [IMAGE]
EXPECTED_FILE is v1.5.3.txt beside this script; IMAGE is the Hercules backend image to check.
The target needs only its data services running; the check never writes, migrates or upgrades.
It checks the installation secrets (SECRET_KEY, LIVE_SERVER_SECRET_KEY, AWS keys and MinIO root
credentials), the image's migrations, a read-only session, no running writers or other DB
connections, Postgres 15, instance 1.5.3 PLANE_COMMUNITY, the 167-row migration ledger, the
schema fingerprint (columns and full types, identity and sequences, constraints, index
definitions with names ignored, extensions, triggers, functions, views), the uploads bucket
and uploaded objects.
Exit 0 compatible, 2 refused, 1 usage or tool error. On exit 2 do not start Hercules and do
not change the database; resolve the named checks and rerun.
Page history is now written on every live save (coalesced per author within 600 s, at most 20
rows per page, pruned daily by stock cleanup). Stock v1.5.3 recorded none, so earlier history
cannot be recovered.
Abandoned MCP uploads leave <key>.upload objects in the uploads bucket. Preflight ignores
them, but they count toward bucket size and backups until an operator removes them."""
from collections import Counter
import hashlib
from pathlib import Path
import re
import subprocess
import sys

WRITERS = ("api", "worker", "beat-worker", "live", "web", "space", "admin", "proxy", "migrator")
READ_ONLY = "PGOPTIONS=-c default_transaction_read_only=on"
REQUIRED_SECRETS = ("SECRET_KEY", "LIVE_SERVER_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
OPTIONAL_MINIO_SECRETS = ("MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD")
SECRET_DEFAULTS = {
    "SECRET_KEY": {"", "change-this-key-on-deployment"},
    "LIVE_SERVER_SECRET_KEY": {"", "change-this-key-on-deployment"},
    "AWS_ACCESS_KEY_ID": {"", "access-key"},
    "AWS_SECRET_ACCESS_KEY": {"", "secret-key"},
    "MINIO_ROOT_USER": {"", "access-key"},
    "MINIO_ROOT_PASSWORD": {"", "secret-key"},
}
CONNECTIONS = """SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()
AND pid <> pg_backend_pid() AND backend_type = 'client backend'"""
LEDGER = "SELECT app || ' ' || name FROM django_migrations"
COLUMN_SQL = r"""SELECT 'col ' || c.table_name || '.' || c.column_name
    || ' type=' || c.data_type
    || ' udt=' || c.udt_name
    || ' fmt=' || format_type(a.atttypid, a.atttypmod)
    || ' len=' || coalesce(c.character_maximum_length::text, '-')
    || ' nprec=' || coalesce(c.numeric_precision::text, '-')
    || ' nscale=' || coalesce(c.numeric_scale::text, '-')
    || ' nradix=' || coalesce(c.numeric_precision_radix::text, '-')
    || ' dtprec=' || coalesce(c.datetime_precision::text, '-')
    || ' elem=' || coalesce((SELECT format_type(t2.oid, NULL) FROM pg_type t2 WHERE t2.oid = t.typelem AND t.typelem <> 0), '-')
    || ' null=' || c.is_nullable
    || ' default=' || coalesce(c.column_default, '')
    || ' identity=' || c.is_identity
    || ' gen=' || coalesce(c.identity_generation, '')
    || ' idstart=' || coalesce(c.identity_start, '')
    || ' idinc=' || coalesce(c.identity_increment, '')
    || ' idmin=' || coalesce(c.identity_minimum, '')
    || ' idmax=' || coalesce(c.identity_maximum, '')
    || ' idcycle=' || c.identity_cycle
    || ' generated=' || c.is_generated
    || ' genexpr=' || coalesce(c.generation_expression, '')
FROM information_schema.columns c
JOIN pg_namespace ns ON ns.nspname = c.table_schema
JOIN pg_class cl ON cl.relnamespace = ns.oid AND cl.relname = c.table_name
JOIN pg_attribute a ON a.attrelid = cl.oid AND a.attname = c.column_name AND a.attnum > 0 AND NOT a.attisdropped
JOIN pg_type t ON t.oid = a.atttypid
WHERE c.table_schema = 'public'"""
SEQUENCE_SQL = r"""SELECT 'seq ' || s.sequencename
    || ' type=' || s.data_type
    || ' start=' || s.start_value
    || ' min=' || s.min_value
    || ' max=' || s.max_value
    || ' inc=' || s.increment_by
    || ' cycle=' || s.cycle
    || ' cache=' || s.cache_size
    || ' ownedby=' || coalesce((
        SELECT d.refobjid::regclass || '.' || a.attname
        FROM pg_class sc
        JOIN pg_namespace sn ON sn.oid = sc.relnamespace
        JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = sc.oid AND d.deptype IN ('a', 'i')
        JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
        WHERE sc.relkind = 'S' AND sc.relname = s.sequencename AND sn.nspname = s.schemaname
        LIMIT 1), '-')
FROM pg_sequences s WHERE s.schemaname = 'public'"""
SCHEMA = "\nUNION ALL ".join([
    COLUMN_SQL,
    r"""SELECT 'con ' || conrelid::regclass || ' ' || contype::text || ' ' || pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace = 'public'::regnamespace""",
    r"""SELECT 'idx ' || tablename || ' ' || regexp_replace(indexdef, '^CREATE (UNIQUE )?INDEX \S+ ON ', 'CREATE \1INDEX ON ') FROM pg_indexes WHERE schemaname = 'public'""",
    r"""SELECT 'ext ' || extname || ' ' || extversion FROM pg_extension""",
    r"""SELECT 'trg ' || tgrelid::regclass || ' ' || pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal""",
    r"""SELECT 'fn ' || pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prokind IN ('f', 'p')""",
    SEQUENCE_SQL,
    r"""SELECT 'view ' || viewname || ' ' || definition FROM pg_views WHERE schemaname = 'public'""",
]) + "\nORDER BY 1"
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
        raise ValueError(f"expected one running {service} in {project}, found {len(ids)}; "
                         f"start the stack services or check COMPOSE_PROJECT with: docker compose -p {project} ps")
    return ids[0]


def label(db, name):
    return subprocess.check_output(["docker", "inspect", "--format", '{{index .Config.Labels "' + name + '"}}', db],
                                   text=True).strip()


def environment_file(db):
    path = Path(label(db, "com.docker.compose.project.environment_file").split(",")[0])
    if str(path) not in ("", ".") and path.is_file():
        return path
    working = label(db, "com.docker.compose.project.working_dir")
    if working:
        for name in ("plane.env", ".env"):
            candidate = Path(working) / name
            if candidate.is_file():
                return candidate
    return None


def read_env(path):
    values = {}
    if not path:
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def bad_secrets(values):
    bad = [key for key in REQUIRED_SECRETS if key not in values or values[key] in SECRET_DEFAULTS[key]]
    bad += [key for key in OPTIONAL_MINIO_SECRETS if key in values and values[key] in SECRET_DEFAULTS[key]]
    return bad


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
            print(f"REFUSED: {', '.join(refusals)}; target is not a compatible Plane v1.5.3 instance; "
                  "nothing was started. Do not start Hercules or change the database; resolve the named checks and rerun")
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
    missing_secrets = bad_secrets(read_env(environment_file(db)))
    check("secrets", not missing_secrets,
          f"missing or default in plane.env: {', '.join(missing_secrets)}; set real values and rerun"
          if missing_secrets else "installation secrets set in plane.env")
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
        check("bucket", False, f"expected one running plane-minio in {project}, found {len(stores)}; "
              f"start the stack services or check COMPOSE_PROJECT with: docker compose -p {project} ps")
    return result()


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit("Usage: preflight.py COMPOSE_PROJECT EXPECTED_FILE [IMAGE]")
    try:
        sys.exit(preflight(*sys.argv[1:]))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
