#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only checkpoints of a fenced stack: checkpoint [--detail] PROJECT OUT; compare [--deltas FILE] BEFORE AFTER; equal BEFORE AFTER. A compare passes only if schema, ledger, ledger applied times, beat schedules, earlier IDs, foreign keys and earlier objects are unchanged. equal requires every checkpoint fact (counts, IDs, foreign keys, permissions, object hashes, links) to be identical. Compare accepts page_version rows removed by stock cleanup (beyond 20 per page) and reports them separately. Identifiers, emails and webhook URLs are recorded as digests by default; --detail records them raw in WORK only. Exit 0 PASS, 1 FAIL."""
import argparse
import collections
import hashlib
from pathlib import Path
import subprocess
import sys

from preflight import COLUMN_SQL, CONNECTIONS, SEQUENCE_SQL, WRITERS, container, container_ids, object_keys, query, read_only

QUERIES = {
    "schema": "\n".join([
        f"{COLUMN_SQL} ORDER BY 1;",
        "SELECT 'idx '||indexname||' '||indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1;",
        "SELECT 'con '||conrelid::regclass||' '||conname||' '||pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1;",
        "SELECT 'ext '||extname||' '||extversion FROM pg_extension ORDER BY 1;",
        "SELECT 'trg '||tgrelid::regclass||' '||pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1;",
        "SELECT 'fn '||pg_get_functiondef(p.oid) FROM pg_proc p WHERE p.pronamespace='public'::regnamespace AND p.prokind IN ('f', 'p') ORDER BY 1;",
        f"{SEQUENCE_SQL} ORDER BY 1;",
        "SELECT 'view '||viewname||' '||definition FROM pg_views WHERE schemaname='public' ORDER BY 1;",
    ]),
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
SELECT 'beat ' || p.name
    || ' task=' || p.task
    || ' enabled=' || p.enabled
    || ' args=' || p.args
    || ' kwargs=' || p.kwargs
    || ' queue=' || coalesce(p.queue, '-')
    || ' exchange=' || coalesce(p.exchange, '-')
    || ' routing_key=' || coalesce(p.routing_key, '-')
    || ' priority=' || coalesce(p.priority::text, '-')
    || ' expires=' || coalesce(p.expires::text, '-')
    || ' one_off=' || p.one_off
    || ' start_time=' || coalesce(p.start_time::text, '-')
    || ' crontab=' || coalesce(c.id::text, '-')
    || ':' || coalesce(c.minute, '-') || ' ' || coalesce(c.hour, '-') || ' ' || coalesce(c.day_of_week, '-')
    || ' ' || coalesce(c.day_of_month, '-') || ' ' || coalesce(c.month_of_year, '-') || ' ' || coalesce(c.timezone, '-')
    || ' interval=' || coalesce(i.id::text, '-')
    || ':' || coalesce(i.every::text, '-') || ' ' || coalesce(i.period, '-')
FROM django_celery_beat_periodictask p
LEFT JOIN django_celery_beat_crontabschedule c ON c.id = p.crontab_id
LEFT JOIN django_celery_beat_intervalschedule i ON i.id = p.interval_id
ORDER BY 1
""",
    "page_versions": r"""
SELECT 'pv '||page_id||' '||to_char(created_at AT TIME ZONE 'UTC', 'YYYYMMDDHH24MISSUS')||' '||id FROM page_versions ORDER BY 1
""",
    "links": r"""
SELECT 'issue_link '||id||' '||issue_id||' '||coalesce(title,'')||' '||url||' '||md5(metadata::text) FROM issue_links ORDER BY 1;
SELECT 'module_link '||id||' '||module_id||' '||coalesce(title,'')||' '||url||' '||md5(metadata::text) FROM module_links ORDER BY 1;
SELECT 'workspace_user_link '||id||' '||owner_id||' '||workspace_id||' '||coalesce(title,'')||' '||url||' '||md5(metadata::text) FROM workspace_user_links ORDER BY 1;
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
                WHEN soft THEN ' WHERE deleted_at IS NULL'
                WHEN isdel THEN ' WHERE NOT is_deleted' ELSE '' END AS live,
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


def digest_token(value):
    return "h:" + hashlib.sha256(value.encode()).hexdigest()[:16]


def digest_ids(text):
    rows = []
    for row in text.splitlines():
        table, value = row.split(" ", 1)
        rows.append(f"{table} {digest_token(value)}")
    return "\n".join(rows)


def digest_page_versions(text):
    rows = []
    for row in text.splitlines():
        parts = row.split(" ")
        if len(parts) == 4:
            rows.append(f"{parts[0]} {digest_token(parts[1])} {parts[2]} {digest_token(parts[3])}")
        else:
            rows.append(digest_token(row))
    return "\n".join(rows)


def digest_perms(text):
    rows = []
    for row in text.splitlines():
        parts = row.split(" ")
        prefix = parts[0]
        if prefix in ("wsm", "pm"):
            parts[1], parts[2] = digest_token(parts[1]), digest_token(parts[2])
        elif prefix == "inv":
            parts[1], parts[2] = digest_token(parts[1]), digest_token(parts[2])
            if parts[4] != "-":
                parts[4] = digest_token(parts[4])
        elif prefix == "user":
            parts[1], parts[2], parts[5] = digest_token(parts[1]), digest_token(parts[2]), digest_token(parts[5])
        elif prefix == "token":
            parts[1], parts[3] = digest_token(parts[1]), digest_token(parts[3])
        elif prefix == "hook":
            parts[1], parts[2] = digest_token(parts[1]), digest_token(parts[2])
            if parts[3] != "-":
                parts[3] = digest_token(parts[3])
        elif prefix == "asset":
            parts[1], parts[2] = digest_token(parts[1]), digest_token(parts[2])
        elif prefix == "pinv":
            parts[1], parts[2] = digest_token(parts[1]), digest_token(parts[2])
            if parts[4] != "-":
                parts[4] = digest_token(parts[4])
        else:
            rows.append(digest_token(row))
            continue
        rows.append(" ".join(parts))
    return "\n".join(rows)


def beat_parts(line):
    _, name, definition = line.split(" ", 2)
    return name, definition


def load_beat_deltas(path):
    deltas = {}
    if path is None:
        return deltas
    for number, raw in enumerate(Path(path).read_text().splitlines(), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        change, comment, reason = raw.partition(" # ")
        if not change.startswith("beat "):
            continue
        if not comment or not reason.strip():
            raise ValueError(f"{Path(path).name}: line {number}: expected 'beat <name> <old definition> -> <new definition> # <Task>, ruling <n>'")
        name, sep, definitions = change[5:].partition(" ")
        old, arrow, new = definitions.partition(" -> ")
        if not sep or not name or not arrow or not old or not new:
            raise ValueError(f"{Path(path).name}: line {number}: expected 'beat <name> <old definition> -> <new definition> # <Task>, ruling <n>'")
        if name in deltas:
            raise ValueError(f"{Path(path).name}: line {number}: duplicate beat delta for {name}")
        deltas[name] = (old, new)
    return deltas


def checkpoint(project, out, detail=False):
    db = container(project, "plane-db")
    read_only(db)
    if any(container_ids(project, service) for service in WRITERS) or query(db, CONNECTIONS) != "0":
        raise ValueError("checkpoint requires a fenced stack")
    out.mkdir()
    for name, sql in QUERIES.items():
        result = query(db, sql)
        if name in ("ids", "live"):
            result = "\n".join(sorted(result.splitlines()))
        if not detail:
            if name == "ids":
                result = digest_ids(result)
            elif name == "perms":
                result = digest_perms(result)
            elif name == "page_versions":
                result = digest_page_versions(result)
        (out / f"{name}.txt").write_text(result + "\n")

    store = container(project, "plane-minio")
    listing = subprocess.check_output(["docker", "exec", store, "ls", "-RA", "/export/uploads"], text=True)
    keys = object_keys(listing, "uploads")
    rows = []
    for key in sorted(keys):
        data = subprocess.check_output([
            "docker", "exec", store, "sh", "-c",
            'MC_HOST_local="http://${MINIO_ROOT_USER}:${MINIO_ROOT_PASSWORD}@127.0.0.1:9000" mc cat "local/uploads/$1"',
            "_", key
        ])
        rows.append(f"object {key} {hashlib.sha256(data).hexdigest()}")
    if not detail:
        rows = [f"object {digest_token(row.split(' ', 2)[1])} {row.split(' ', 2)[2]}" for row in rows]
    (out / "objects.txt").write_text("".join(row + "\n" for row in rows))
    for name in ("schema", "ledger", "ids", "fk", "objects", "links"):
        print(f"{name} {len(lines(out, name))} lines")
    beat_lines = lines(out, "beat")
    beat_digest = hashlib.sha256("\n".join(beat_lines).encode()).hexdigest()
    print(f"beat {len(beat_lines)} definitions sha256 {beat_digest}")


def lines(directory, name):
    return (directory / f"{name}.txt").read_text().splitlines()


def optional_lines(directory, name):
    path = directory / f"{name}.txt"
    return path.read_text().splitlines() if path.exists() else []


def page_version_times(directory):
    rows = {}
    for row in optional_lines(directory, "page_versions"):
        parts = row.split(" ")
        if len(parts) == 4 and parts[0] == "pv":
            rows[parts[3]] = (parts[1], parts[2])
    return rows

def compare(before, after, deltas_path=None):
    failed = []

    def check(name, ok, detail):
        print(f"{'ok' if ok else 'FAIL'} {name}: {detail}")
        if not ok:
            failed.append(name)

    for name in ("schema", "ledger", "ledger-applied"):
        old, new = lines(before, name), lines(after, name)
        check(name, old == new, f"{len(new)} lines, {'identical' if old == new else 'changed'}")
    old_beat, new_beat = lines(before, "beat"), lines(after, "beat")
    old_digest = hashlib.sha256("\n".join(old_beat).encode()).hexdigest()
    new_digest = hashlib.sha256("\n".join(new_beat).encode()).hexdigest()
    print(f"beat digest {old_digest} -> {new_digest}")
    beat_deltas = load_beat_deltas(deltas_path)
    if old_beat == new_beat:
        if beat_deltas:
            for name in sorted(beat_deltas):
                old_definition, new_definition = beat_deltas[name]
                print(f"UNUSED beat {name} {old_definition} -> {new_definition}")
            check("beat", False, "listed beat delta is unused; remove it from deltas.txt")
        else:
            check("beat", True, f"{len(new_beat)} schedule definitions, identical")
    else:
        old_map = dict(beat_parts(line) for line in old_beat)
        new_map = dict(beat_parts(line) for line in new_beat)

        def matches(listed, actual):
            if actual is None:
                return listed in ("-", "missing")
            return listed == actual

        used, ok = set(), True
        for name in sorted(old_map.keys() | new_map.keys()):
            old_definition, new_definition = old_map.get(name), new_map.get(name)
            if old_definition == new_definition:
                continue
            listed = beat_deltas.get(name)
            if listed and matches(listed[0], old_definition) and matches(listed[1], new_definition):
                used.add(name)
                print(f"DELTA beat {name}")
            else:
                ok = False
        for name in sorted(set(beat_deltas) - used):
            old_definition, new_definition = beat_deltas[name]
            print(f"UNUSED beat {name} {old_definition} -> {new_definition}")
            ok = False
        if ok:
            check("beat", True, f"{len(new_beat)} schedule definitions, {len(used)} listed deltas")
        else:
            check("beat", False, "schedule definitions changed")
    old_ids, new_ids = set(lines(before, "ids")), set(lines(after, "ids"))
    lost = sorted(old_ids - new_ids)
    unexpected, pruned = [], []
    if lost:
        old_times, new_times = page_version_times(before), page_version_times(after)
        surviving = {}
        for row in new_ids:
            table, _, token = row.partition(" ")
            if table == "page_versions" and token in new_times:
                page, when = new_times[token]
                surviving.setdefault(page, []).append(when)
        for row in lost:
            table, _, token = row.partition(" ")
            meta = old_times.get(token) if table == "page_versions" else None
            if meta is not None:
                page, when = meta
                times = sorted(surviving.get(page, []), reverse=True)
                if len(times) >= 20 and when <= times[19]:
                    pruned.append(row)
                    continue
            unexpected.append(row)
        if pruned:
            print(f"page_version rows removed by stock cleanup: {len(pruned)} (expected, not an identity loss)")
    check("identity", not unexpected, f"{len(old_ids)} earlier IDs, {len(unexpected)} missing {unexpected[:5]}")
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
    print("FAIL: " + ", ".join(failed) + "; do not switch this copy to Hercules" if failed
          else "PASS: schema and ledger unchanged, earlier IDs kept, no orphan foreign keys, objects intact")
    return int(bool(failed))


EQUAL_FILES = (
    "schema", "ledger", "ledger-applied", "beat", "ids", "fk", "objects", "perms", "counts", "live", "links",
    "instance", "page_versions",
)


def equal(before, after):
    failed = []
    for name in EQUAL_FILES:
        old = lines(before, name)
        new = lines(after, name)
        ok = old == new
        print(f"{'ok' if ok else 'FAIL'} equal {name}: {len(new)} lines, {'identical' if ok else 'changed'}")
        if not ok:
            failed.append(name)
            for line in list(dict.fromkeys(old + new)):
                if line not in old:
                    print(f"+ {line}")
                    break
            for line in list(dict.fromkeys(old)):
                if line not in new:
                    print(f"- {line}")
                    break
    print("PASS: checkpoint facts identical" if not failed
          else "FAIL: checkpoint facts differ: " + ", ".join(failed) + "; do not trust this restore")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    capture = commands.add_parser("checkpoint")
    capture.add_argument("project")
    capture.add_argument("out", type=Path)
    capture.add_argument("--detail", action="store_true")
    diff = commands.add_parser("compare")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--deltas", type=Path)
    strict = commands.add_parser("equal")
    strict.add_argument("before", type=Path)
    strict.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "checkpoint":
            checkpoint(args.project, args.out, args.detail)
        elif args.action == "equal":
            sys.exit(equal(args.before, args.after))
        else:
            sys.exit(compare(args.before, args.after, args.deltas))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
