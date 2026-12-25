#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Capture and compare read-only checkpoints of a fenced round-trip stack."""
import argparse
import collections
import hashlib
from pathlib import Path
import subprocess
import sys

from preflight import CONNECTIONS, WRITERS, container, container_ids, object_keys, query, read_only

QUERIES = {
    "schema": r"""
SELECT 'col '||table_name||'.'||column_name||' '||data_type||' '||is_nullable||' '||coalesce(column_default,'') FROM information_schema.columns WHERE table_schema='public' ORDER BY 1;
SELECT 'idx '||indexname||' '||indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1;
SELECT 'con '||conrelid::regclass||' '||conname||' '||pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1;
SELECT 'ext '||extname||' '||extversion FROM pg_extension ORDER BY 1;
SELECT 'trg '||tgrelid::regclass||' '||pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1;
SELECT 'fn '||pg_get_functiondef(p.oid) FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.prokind IN ('f', 'p') ORDER BY 1;
SELECT 'seq '||sequencename FROM pg_sequences WHERE schemaname='public' ORDER BY 1;
SELECT 'view '||viewname||' '||definition FROM pg_views WHERE schemaname='public' ORDER BY 1;
""",
    "ids": r"""
SELECT format('SELECT %L||id::text FROM public.%I', table_name||' ', table_name) FROM information_schema.columns WHERE table_schema='public' AND column_name='id' AND table_name IN (SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE') ORDER BY 1
\gexec
""",
    "counts": r"""
SELECT format('SELECT %L||count(*) FROM public.%I', 'count '||table_name||' ', table_name) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY 1
\gexec
""",
    "fk": r"""
SELECT format('SELECT %L||count(*) FROM %s c WHERE %s AND NOT EXISTS (SELECT 1 FROM %s p WHERE %s)',
  'fk '||conrelid::regclass||' '||conname||' orphans ', conrelid::regclass,
  (SELECT string_agg(format('c.%I IS NOT NULL', a.attname), ' AND ') FROM unnest(conkey) k JOIN pg_attribute a ON a.attrelid=conrelid AND a.attnum=k),
  confrelid::regclass,
  (SELECT string_agg(format('p.%I = c.%I', pa.attname, ca.attname), ' AND ') FROM unnest(conkey, confkey) AS u(ck, fk) JOIN pg_attribute ca ON ca.attrelid=conrelid AND ca.attnum=u.ck JOIN pg_attribute pa ON pa.attrelid=confrelid AND pa.attnum=u.fk))
FROM pg_constraint WHERE contype='f' AND connamespace='public'::regnamespace ORDER BY 1
\gexec
""",
    "perms": r"""
SELECT 'wsm '||workspace_id||' '||member_id||' '||role||' '||is_active||' '||(deleted_at IS NULL) FROM workspace_members ORDER BY 1;
SELECT 'pm '||project_id||' '||member_id||' '||role||' '||is_active||' '||(deleted_at IS NULL) FROM project_members ORDER BY 1;
SELECT 'inv '||workspace_id||' '||email||' '||role||' '||coalesce(md5(token), '-') FROM workspace_member_invites ORDER BY 1;
SELECT 'user '||id||' '||email||' '||is_active||' '||is_superuser||' '||md5(password) FROM users ORDER BY 1;
SELECT 'token '||user_id||' '||label||' '||md5(token) FROM api_tokens ORDER BY 1;
SELECT 'hook '||id||' '||url||' '||coalesce(md5(secret_key), '-') FROM webhooks ORDER BY 1;
SELECT 'asset '||id||' '||asset||' '||is_uploaded||' '||(deleted_at IS NULL) FROM file_assets ORDER BY 1;
SELECT 'pinv '||project_id||' '||email||' '||role||' '||coalesce(md5(token), '-') FROM project_member_invites ORDER BY 1;
""",
    "ledger": r"""
SELECT app||' '||name FROM django_migrations ORDER BY app, name
""",
    "ledger-applied": r"""
SELECT app||' '||name||' '||applied||' '||id FROM django_migrations ORDER BY app, name, id
""",
    "instance": r"""
SELECT md5(row_to_json(instances)::text) FROM instances ORDER BY id
""",
    "beat": r"""
SELECT name||' '||task||' '||enabled||' '||coalesce(crontab_id::text,'-')||' '||coalesce(interval_id::text,'-') FROM django_celery_beat_periodictask ORDER BY 1
""",
    "live": r"""
WITH tables AS (
    SELECT t.table_name,
           bool_or(c.column_name = 'deleted_at') AS soft,
           bool_or(c.column_name = 'is_deleted') AS isdel
    FROM information_schema.tables t
    JOIN information_schema.columns c ON c.table_schema = t.table_schema AND c.table_name = t.table_name
    WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
    GROUP BY t.table_name
), preds AS (
    SELECT table_name,
           CASE WHEN soft AND isdel THEN ' WHERE deleted_at IS NULL AND NOT is_deleted'
                WHEN soft THEN ' WHERE deleted_at IS NULL' ELSE '' END AS live,
           CASE WHEN soft AND isdel THEN ' WHERE deleted_at IS NOT NULL OR is_deleted'
                WHEN soft THEN ' WHERE deleted_at IS NOT NULL'
                WHEN isdel THEN ' WHERE is_deleted' END AS dead
    FROM tables
)
SELECT format('SELECT %L || count(*) FROM public.%I%s', 'count ' || table_name || ' ', table_name, live) FROM preds
UNION ALL
SELECT format('SELECT %L || count(*) FROM public.%I%s', 'deleted ' || table_name || ' ', table_name, dead) FROM preds WHERE dead IS NOT NULL
\gexec
""",
}


def checkpoint(project, out):
    db = container(project, "plane-db")
    read_only(db)
    if any(container_ids(project, service) for service in WRITERS) or query(db, CONNECTIONS) != "0":
        raise ValueError("checkpoint requires a fenced stack")
    out.mkdir()
    for name, sql in QUERIES.items():
        result = query(db, sql)
        if name in ("ids", "live"):
            result = "\n".join(sorted(result.splitlines()))
        (out / f"{name}.txt").write_text(result + "\n")

    store = container(project, "plane-minio")
    listing = subprocess.check_output(["docker", "exec", store, "ls", "-RA", "/export/uploads"], text=True)
    keys = object_keys(listing, "uploads")
    with (out / "objects.txt").open("w") as objects:
        for key in sorted(keys):
            data = subprocess.check_output([
                "docker", "exec", store, "sh", "-c",
                'MC_HOST_local="http://${MINIO_ROOT_USER}:${MINIO_ROOT_PASSWORD}@127.0.0.1:9000" mc cat "local/uploads/$1"',
                "_", key
            ])
            print(f"object {key} {hashlib.sha256(data).hexdigest()}", file=objects)
    for name in ("schema", "ledger", "ids", "fk", "objects"):
        print(f"{name} {len(lines(out, name))} lines")


def lines(directory, name):
    return (directory / f"{name}.txt").read_text().splitlines()

def compare(before, after):
    failed = []

    def check(name, ok, detail):
        print(f"{'ok' if ok else 'FAIL'} {name}: {detail}")
        if not ok:
            failed.append(name)

    for name in ("schema", "ledger", "ledger-applied", "beat"):
        old, new = lines(before, name), lines(after, name)
        check(name, old == new, f"{len(new)} lines, {'identical' if old == new else 'changed'}")
    old_ids, new_ids = set(lines(before, "ids")), set(lines(after, "ids"))
    lost = sorted(old_ids - new_ids)
    check("identity", not lost, f"{len(old_ids)} earlier IDs, {len(lost)} missing {lost[:5]}")
    additions = collections.Counter(row.split()[0] for row in new_ids - old_ids)
    print("new ids: " + ", ".join(f"{table} +{count}" for table, count in sorted(additions.items())))
    edges = lines(after, "fk")
    orphans = [edge for edge in edges if not edge.endswith(" 0")]
    check("fk closure", bool(edges) and not orphans, f"{len(edges)} edges, {len(orphans)} with orphans {orphans[:3]}")
    old_objects, new_objects = set(lines(before, "objects")), set(lines(after, "objects"))
    missing = sorted(old_objects - new_objects)
    check("objects", not missing, f"{len(old_objects)} earlier objects, {len(missing)} missing or changed, "
          f"{len(new_objects - old_objects)} new")
    old_perms, new_perms = set(lines(before, "perms")), set(lines(after, "perms"))
    for prefix, changes in (("-", old_perms - new_perms), ("+", new_perms - old_perms)):
        for row in sorted(changes):
            print(f"perm {prefix} {row}")
    for family in ("counts", "live"):
        old = dict(row.rsplit(" ", 1) for row in lines(before, family))
        new = dict(row.rsplit(" ", 1) for row in lines(after, family))
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                print(f"{family} {key} {old.get(key)} -> {new.get(key)}")
    print("FAIL: " + ", ".join(failed) if failed else "PASS: schema and ledger unchanged, identity kept, links closed, objects intact")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    capture = commands.add_parser("checkpoint")
    capture.add_argument("project")
    capture.add_argument("out", type=Path)
    diff = commands.add_parser("compare")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "checkpoint":
            checkpoint(args.project, args.out)
        else:
            sys.exit(compare(args.before, args.after))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
