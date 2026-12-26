#!/usr/bin/env python3
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only installation inventory (stdlib only).
Usage: inventory.py COMPOSE_PROJECT OUT_FILE
Runs on the installation host (Linux with GNU tools, python3 3.8+) with Docker rights, against COMPOSE_PROJECT, the compose project name of the running stack; OUT_FILE must not exist, is mode 600 and sits outside the checkout.
Reads only: docker ps/inspect/image inspect/logs/info, docker exec of cat/ls/psql, and df -P; no HTTP requests.
Every SQL statement runs in a server-enforced read-only session (PGOPTIONS default_transaction_read_only=on); a probe UPDATE ... WHERE false is refused before any other query runs.
Prints secret and other non-allowlisted env values and encrypted config values only as <set>/<empty>; webhook URLs as host only. It does print container images, ports, volume and host paths, config key names, ENABLE_*/IS_* flags and counts.
INV-99 re-hashes schema, migration ledger, objects and row counts after all reads and prints unchanged or CHANGED."""
# Labels: installation = facts only this running host has, mandatory cutover evidence; both = valid on the installation, a restored copy or the fixture; fixture = reported here, judged only on the disposable fixture.
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
import subprocess
import sys
import urllib.parse

if len(sys.argv) != 3:
    sys.exit("Usage: inventory.py COMPOSE_PROJECT OUT_FILE")
PROJECT, OUT = sys.argv[1], Path(sys.argv[2]).resolve()
for parent in Path(__file__).resolve().parents:
    if (parent / ".git").exists():
        if parent in OUT.parents:
            sys.exit("error: OUT_FILE must be outside the checkout")
        break
if OUT.exists():
    sys.exit(f"error: OUT_FILE {OUT} already exists")
os.umask(0o077)
lines = []
SAFE_ENV = {"APP_RELEASE", "WEB_URL", "CORS_ALLOWED_ORIGINS", "USE_MINIO", "AWS_REGION", "AWS_S3_BUCKET_NAME", "AWS_S3_ENDPOINT_URL",
            "FILE_SIZE_LIMIT", "GUNICORN_WORKERS", "DEBUG", "POSTGRES_DB", "PGHOST", "REDIS_HOST", "RABBITMQ_HOST", "RABBITMQ_VHOST",
            "API_KEY_RATE_LIMIT", "AUTHENTICATION_RATE_LIMIT", "WEBHOOK_ALLOWED_IPS", "WEBHOOK_ALLOWED_HOSTS", "SITE_ADDRESS",
            "LISTEN_HTTP_PORT", "LISTEN_HTTPS_PORT", "CERT_EMAIL", "TRUSTED_PROXIES", "MINIO_ENDPOINT_SSL", "API_BASE_URL"}


def shown_env(key, value):
    if key in SAFE_ENV and ("://" not in value or not any(c in value for c in "@?#")):
        return value
    return "<set>" if value else "<empty>"


READ_VERBS = {("docker", "ps"), ("docker", "inspect"), ("docker", "image"), ("docker", "logs"), ("docker", "info"), ("docker", "exec"), ("df", "-P")}
READ_ONLY = "PGOPTIONS=-c default_transaction_read_only=on"


def allowed(cmd):
    if tuple(cmd[:2]) not in READ_VERBS:
        return False
    if cmd[1] == "image":
        return cmd[2:3] == ("inspect",)
    if cmd[1] == "exec":
        if cmd[2:3] == ("-e",):
            return cmd[3:4] == (READ_ONLY,) and cmd[5:6] == ("psql",)
        return cmd[3:] in {
            ("cat", "/config/caddy/autosave.json"),
            ("ls", "-lRA", "--time-style=+%s", "/export"),
        }
    return True


def run_full(*cmd, check=True):
    if not allowed(cmd):
        sys.exit(f"error: refused non-read command: {' '.join(cmd[:4])}")
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def run(*cmd):
    return run_full(*cmd).stdout


def emit(check, access, key, value):
    lines.append(f"{check} [{access}] {key}: {value}")


def container(service):
    ids = run("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}",
              "--filter", f"label=com.docker.compose.service={service}").split()
    if len(ids) != 1:
        sys.exit(f"error: expected one running {service} container in {PROJECT}, found {len(ids)}; "
                 f"start the stack services or check COMPOSE_PROJECT with: docker compose -p {PROJECT} ps")
    return ids[0]


def object_files():
    """(path, size, mtime) of every stored object file under /export, skipping MinIO's own .minio.sys tree."""
    files, cur = [], None
    for line in run("docker", "exec", container("plane-minio"), "ls", "-lRA", "--time-style=+%s", "/export").splitlines():
        if line.endswith(":") and line.startswith("/export"):
            cur = line[len("/export/"):-1]
        elif line.startswith("-") and cur is not None and not cur.startswith(".minio.sys"):
            f = line.split(None, 6)
            files.append((f"{cur}/{f[6]}", f[4], f[5]))
    return files


DB = container("plane-db")


def query_db(query, *, check=True):
    return run_full("docker", "exec", "-e", READ_ONLY, DB,
                    "psql", "-h", "/var/run/postgresql", "-w", "-U", "plane", "-d", "plane",
                    "-X", "-tA", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-c", query, check=check)


def sql(query):
    return [row.split("\t") for row in query_db(query).stdout.splitlines() if row]


# read-only guard: the server must refuse a write before anything else runs
probe = query_db("UPDATE instances SET instance_name = instance_name WHERE false", check=False)
if probe.returncode == 0 or "cannot execute UPDATE in a read-only transaction" not in probe.stderr:
    sys.exit("error: database session is not read-only; nothing was inventoried")
emit("INV-00", "both", "db.read_only_probe", "refused (cannot execute UPDATE in a read-only transaction)")


def fingerprint():
    schema = sql("""SELECT table_name, column_name, data_type, is_nullable, coalesce(column_default,'') FROM information_schema.columns
                    WHERE table_schema='public' ORDER BY 1,2""")
    schema += sql("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY 1")
    schema += sql("SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1")
    ledger = sql("SELECT app, name, applied FROM django_migrations ORDER BY id")
    statements = sql("""SELECT format('SELECT %L, count(*) FROM public.%I', table_name, table_name)
                        FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'
                        ORDER BY table_name""")
    counts = sql(" UNION ALL ".join(row[0] for row in statements) + " ORDER BY 1")
    objects = "\n".join(" ".join(f) for f in object_files())
    d = lambda rows: hashlib.sha256("\n".join("\t".join(r) for r in rows).encode()).hexdigest()
    return {"schema": d(schema), "ledger": d(ledger), "counts": dict(counts), "objects": hashlib.sha256(objects.encode()).hexdigest()}


before = fingerprint()

# INV-01 version and edition from the database row
inst = sql("SELECT current_version, latest_version, edition, is_telemetry_enabled FROM instances")[0]
emit("INV-01", "both", "instance.current_version", inst[0])
emit("INV-01", "both", "instance.edition", inst[2])
emit("INV-01", "both", "db.instances", "|".join(inst))

# INV-02 images and containers
for cid in run("docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}").split():
    i = json.loads(run("docker", "inspect", cid))[0]
    svc = i["Config"]["Labels"].get("com.docker.compose.service")
    digests = json.loads(run("docker", "image", "inspect", i["Image"], "--format", "{{json .RepoDigests}}"))
    emit("INV-02", "installation", f"container.{svc}", f'{i["Config"]["Image"]} digest={",".join(digests) or "none"} state={i["State"]["Status"]} restarts={i["RestartCount"]}')
    env = dict(e.split("=", 1) for e in i["Config"]["Env"])
    emit("INV-05", "installation", f"env.{svc}", " ".join(f"{k}={shown_env(k, env[k])}" for k in sorted(env)))
    ports = [f'{p.get("HostIp")}:{p.get("HostPort")}->{k}' for k, v in (i["NetworkSettings"]["Ports"] or {}).items() for p in (v or [])]
    if ports:
        emit("INV-04", "installation", f"ports.{svc}", " ".join(ports))
    mounts = [f'{m["Type"]}:{m.get("Name") or m["Source"]}->{m["Destination"]}' for m in i["Mounts"]]
    emit("INV-04", "installation", f"mounts.{svc}", " ".join(mounts) or "none")

# INV-03 migration ledger and database engine
for app, n in sql("SELECT app, count(*) FROM django_migrations GROUP BY 1 ORDER BY 1"):
    emit("INV-03", "both", f"migrations.{app}", n)
emit("INV-03", "both", "migrations.last", " ".join("|".join(r) for r in sql("SELECT app, name FROM django_migrations WHERE app='db' ORDER BY id DESC LIMIT 1")))
emit("INV-03", "both", "db.version", sql("SELECT version()")[0][0])
emit("INV-03", "both", "db.extensions", " ".join("=".join(r) for r in sql("SELECT extname, extversion FROM pg_extension ORDER BY 1")))
emit("INV-03", "both", "db.encoding", "|".join(sql("SELECT pg_encoding_to_char(encoding), datcollate FROM pg_database WHERE datname=current_database()")[0]))
emit("INV-03", "both", "db.size_bytes", sql("SELECT pg_database_size(current_database())")[0][0])

# INV-04 proxy configuration
proxy = container("proxy")
cfg = run("docker", "exec", proxy, "cat", "/config/caddy/autosave.json")
emit("INV-04", "installation", "proxy.caddy_sha256", hashlib.sha256(cfg.encode()).hexdigest())
routes = json.loads(cfg)["apps"]["http"]["servers"]
emit("INV-04", "installation", "proxy.listen", " ".join(l for s in routes.values() for l in s.get("listen", [])))
emit("INV-04", "installation", "proxy.paths", " ".join(sorted({p for s in routes.values() for r in s.get("routes", []) for m in r.get("match", []) for p in m.get("path", [])})))

# INV-05 auth configuration (names and flags only; values of secrets never read out)
for k, v, enc in sql("SELECT key, CASE WHEN is_encrypted THEN '' ELSE coalesce(value,'') END, is_encrypted::text FROM instance_configurations ORDER BY 1"):
    shown = v if (k.startswith(("ENABLE_", "IS_")) or k in ("EMAIL_PORT", "EMAIL_USE_TLS", "EMAIL_USE_SSL")) and enc == "false" else ("<set>" if v or enc == "true" else "<empty>")
    emit("INV-05", "both", f"config.{k}", shown)
emit("INV-05", "both", "auth.accounts_by_provider", " ".join("=".join(r) for r in sql("SELECT provider, count(*) FROM accounts GROUP BY 1 ORDER BY 1")) or "none")
emit("INV-05", "both", "auth.users", "|".join(sql("SELECT count(*), count(*) FILTER (WHERE is_active), count(*) FILTER (WHERE is_password_autoset) FROM users")[0]))
emit("INV-05", "both", "auth.instance_admins", sql("SELECT count(*) FROM instance_admins")[0][0])

# INV-06 workers and schedules
for svc, marker in (("worker", "Connected to amqp://"), ("beat-worker", "celery beat v")):
    cid = container(svc)
    started = json.loads(run("docker", "inspect", cid))[0]["State"]["StartedAt"]
    logs = run_full("docker", "logs", "--since", started, cid)
    emit("INV-06", "installation", f"{svc}.started", f"{started} marker={'present' if marker in logs.stdout + logs.stderr else 'absent'}")
for name, task, enabled, last in sql("SELECT name, task, enabled::text, coalesce(last_run_at::text,'never') FROM django_celery_beat_periodictask ORDER BY 1"):
    emit("INV-06", "both", f"beat.{name}", f"{task} enabled={enabled} last_run={last}")

# INV-07 object store layout
listing = [p for p, _, _ in object_files() if p.endswith("/xl.meta")]
emit("INV-07", "installation", "objects.count", len(listing))
emit("INV-07", "installation", "objects.buckets", " ".join(sorted({l.split("/")[0] for l in listing})))
emit("INV-07", "installation", "objects.prefixes", len({"/".join(l.split("/")[:2]) for l in listing}))
emit("INV-07", "both", "db.file_assets", " ".join("=".join(r) for r in sql("SELECT entity_type, count(*) FROM file_assets GROUP BY 1 ORDER BY 1")))
emit("INV-07", "both", "db.file_assets_uploaded", "|".join(sql("SELECT count(*) FILTER (WHERE is_uploaded), count(*) FILTER (WHERE NOT is_uploaded), coalesce(sum(size),0) FROM file_assets")[0]))

# INV-08 integrations and webhooks (hosts only, never paths or secrets)
for t in ("integrations", "workspace_integrations", "github_repositories", "github_repository_syncs", "github_issue_syncs", "github_comment_syncs", "slack_project_syncs", "importers", "social_login_connections"):
    emit("INV-08", "both", f"table.{t}", sql(f'SELECT count(*) FROM public."{t}" WHERE deleted_at IS NULL')[0][0])
webhooks = Counter((urllib.parse.urlsplit(url).hostname or "<unknown>", active)
                   for url, active in sql("SELECT url, is_active::text FROM webhooks WHERE deleted_at IS NULL"))
emit("INV-08", "both", "webhooks", " ".join(f"{host}|{active}|{count}"
                                           for (host, active), count in sorted(webhooks.items())) or "none")
emit("INV-08", "both", "webhook_logs", sql("SELECT count(*) FROM webhook_logs WHERE deleted_at IS NULL")[0][0])
emit("INV-08", "both", "api_tokens", "|".join(sql("SELECT count(*), count(*) FILTER (WHERE is_active) FROM api_tokens WHERE deleted_at IS NULL")[0]))

# INV-09 Intake usage (decision C)
for st, n in sql("SELECT status, count(*) FROM intake_issues WHERE deleted_at IS NULL GROUP BY 1 ORDER BY 1"):
    emit("INV-09", "both", f"intake.status.{st}", n)
emit("INV-09", "both", "intake.projects_enabled", sql("SELECT count(*) FROM projects WHERE intake_view AND deleted_at IS NULL")[0][0])
emit("INV-09", "both", "intake.pending", " ".join("|".join(r) for r in sql("""SELECT p.identifier||'-'||i.sequence_id, ii.source FROM intake_issues ii JOIN issues i ON i.id=ii.issue_id
    JOIN projects p ON p.id=ii.project_id WHERE ii.deleted_at IS NULL AND ii.status=-2 ORDER BY 1""")) or "none")
emit("INV-09", "both", "intake.snoozed_expired", sql("SELECT count(*) FROM intake_issues WHERE status=0 AND snoozed_till <= now() AND deleted_at IS NULL")[0][0])
emit("INV-09", "both", "intake.attachments", sql("SELECT count(*) FROM file_assets f JOIN intake_issues ii ON ii.issue_id=f.issue_id WHERE ii.deleted_at IS NULL AND f.deleted_at IS NULL AND NOT f.is_deleted")[0][0])

# INV-10 public publishing (decision D)
emit("INV-10", "both", "deploy_boards", " ".join("|".join(r) for r in sql("""SELECT d.entity_name, coalesce(p.identifier,''), d.anchor, (d.intake_id IS NOT NULL)::text FROM deploy_boards d
    LEFT JOIN projects p ON p.id=d.project_id WHERE d.deleted_at IS NULL ORDER BY 2""")) or "none")
emit("INV-10", "both", "pages.public", sql("SELECT count(*) FROM pages WHERE access=0 AND deleted_at IS NULL")[0][0])

# INV-12 Stickies (decision A); per workspace slug, counts only
emit("INV-12", "both", "stickies", "|".join(sql("SELECT count(*) FILTER (WHERE deleted_at IS NULL), count(*) FILTER (WHERE deleted_at IS NOT NULL) FROM stickies")[0]))
emit("INV-12", "both", "stickies.by_workspace", " ".join("|".join(r) for r in sql("""SELECT w.slug, count(*) FROM stickies s JOIN workspaces w ON w.id=s.workspace_id
    WHERE s.deleted_at IS NULL GROUP BY 1 ORDER BY 1""")) or "none")

# INV-13 saved analytic views (decision B); per workspace slug, counts only
emit("INV-13", "both", "analytic_views", "|".join(sql("SELECT count(*) FILTER (WHERE deleted_at IS NULL), count(*) FILTER (WHERE deleted_at IS NOT NULL) FROM analytic_views")[0]))
emit("INV-13", "both", "analytic_views.by_workspace", " ".join("|".join(r) for r in sql("""SELECT w.slug, count(*) FROM analytic_views a JOIN workspaces w ON w.id=a.workspace_id
    WHERE a.deleted_at IS NULL GROUP BY 1 ORDER BY 1""")) or "none")

# INV-11 host headroom
mem = dict(l.split(":", 1) for l in open("/proc/meminfo", encoding="utf-8"))
emit("INV-11", "installation", "host.cores", os.cpu_count())
emit("INV-11", "installation", "host.mem", " ".join(f"{k}={mem[k].strip()}" for k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")))
root = run("docker", "info", "--format", "{{.DockerRootDir}}").strip()
emit("INV-11", "installation", "host.docker_root", root)
emit("INV-11", "installation", "host.disk", " ".join(run("df", "-P", "-B1", "/").splitlines()[1].split()[1:4]))

after = fingerprint()
for k in ("schema", "ledger", "objects"):
    emit("INV-99", "both", f"readonly.{k}", "unchanged" if before[k] == after[k] else f"CHANGED {before[k][:12]} -> {after[k][:12]}")
changed = sorted(t for t in before["counts"].keys() | after["counts"].keys() if before["counts"].get(t) != after["counts"][t])
emit("INV-99", "fixture", "readonly.row_counts", "unchanged" if not changed else "changed (expected on a live installation; not judged): " + " ".join(f"{t}:{before['counts'].get(t)}->{after['counts'][t]}" for t in changed))
with open(OUT, "x", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print(f"INVENTORY {len(lines)} lines -> {OUT}")
if any(before[key] != after[key] for key in ("schema", "ledger", "objects")):
    sys.exit("error: schema, ledger or objects changed during inventory; see INV-99")
