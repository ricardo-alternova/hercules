#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: fixture.sh STATE up|seed TAG|verify|stop|destroy
# STATE is a dedicated directory outside the checkout holding stack/, plane.env (secrets), password, record.txt and manifest.txt; kept mode 700.
# up boots the disposable Plane v1.5.3 fixture as compose project hercules-fixture (one per machine) on 127.0.0.1:8288 and :8643, with vendor and fixture hostnames at loopback.
# seed TAG creates the synthetic dataset through the API; same TAG reruns create nothing; the first seed writes STATE/manifest.txt.
# verify compares the live manifest (names, live-row counts, rich-content and object digests; sessions and webhook_logs excluded) with STATE/manifest.txt.
# verify PASS means the fixture still matches the seed; FAIL means it changed since.
# stop stops containers and keeps volumes; destroy removes containers, volumes and STATE and cannot be undone.
# The kept fixture is for later epics: run only verify against it and reseed only through seed with its tag.
# Needs Linux (ss, flock, GNU realpath), Docker Compose, python3, openssl and curl; ~4.7 GB images, ~2.1 GiB RAM.
set -euo pipefail
umask 077

fail() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage='Usage: fixture.sh STATE up|seed TAG|verify|stop|destroy; see the header comment'
[[ $# -ge 2 && -n $1 ]] || fail "$usage"
action=$2
case "$action" in
    seed) [[ $# == 3 && $3 =~ ^[a-z0-9][a-z0-9-]*$ ]] || fail "$usage (TAG uses lowercase letters, digits and hyphens)";;
    up|verify|stop|destroy) [[ $# == 2 ]] || fail "$usage";;
    *) fail "$usage";;
esac

fixture=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
root=$(git -C "$fixture" rev-parse --show-toplevel)
state=$(realpath -m -- "$1")
case "$state/" in "$root/"*) fail "STATE must be outside the checkout";; esac
case "$root/" in "$state/"*) fail "STATE must be a dedicated fixture directory";; esac
[[ $state != / ]] || fail "STATE must be a dedicated fixture directory"
stack=$state/stack
env_file=$state/plane.env
base=http://localhost:8288
project=hercules-fixture

exec 9>>"/tmp/$project-$UID.lock"
flock -n 9 || fail "A fixture invocation is already running"
# Prevent another STATE from operating on the singleton compose project.
owners=$(docker ps -a --filter "label=com.docker.compose.project=$project" --format '{{.Label "com.docker.compose.project.working_dir"}}' | sort -u)
[[ -z $owners || $owners == "$stack" ]] || fail "$project is already used by another STATE (working dir $owners); run verify or destroy with that STATE"
[[ $action == up || -f $env_file ]] || fail "No $env_file in $state; run up with this STATE first, or remove the project containers: docker compose -p $project down -v --remove-orphans"

dc() (
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
    done < "$stack/variables.env"
    docker compose -p "$project" --env-file "$env_file" \
        -f "$stack/docker-compose.yml" -f "$stack/pin.yml" -f "$stack/fixture.yml" "$@"
)

manifest() {
    local raw content digest listing folder rel name hash
    raw=$(dc exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 <<'SQL'
BEGIN TRANSACTION READ ONLY;
SELECT 'workspace '||slug||' '||name FROM workspaces WHERE deleted_at IS NULL ORDER BY 1;
SELECT 'project '||w.slug||' '||p.identifier||' '||p.name||' network='||p.network||' intake='||p.intake_view FROM projects p JOIN workspaces w ON w.id=p.workspace_id WHERE p.deleted_at IS NULL AND w.deleted_at IS NULL ORDER BY 1;
SELECT 'user '||email FROM users ORDER BY 1;
SELECT 'ws_member '||w.slug||' '||u.email||' '||m.role FROM workspace_members m JOIN workspaces w ON w.id=m.workspace_id JOIN users u ON u.id=m.member_id WHERE m.deleted_at IS NULL AND w.deleted_at IS NULL ORDER BY 1;
SELECT 'proj_member '||p.identifier||' '||u.email||' '||m.role FROM project_members m JOIN projects p ON p.id=m.project_id JOIN users u ON u.id=m.member_id WHERE m.deleted_at IS NULL AND p.deleted_at IS NULL ORDER BY 1;
SELECT 'invite '||w.slug||' '||i.email||' '||i.role||' accepted='||i.accepted FROM workspace_member_invites i JOIN workspaces w ON w.id=i.workspace_id WHERE i.deleted_at IS NULL AND w.deleted_at IS NULL ORDER BY 1;
SELECT 'issue '||p.identifier||'-'||i.sequence_id||' '||i.name||' archived='||(i.archived_at IS NOT NULL) FROM issues i JOIN projects p ON p.id=i.project_id WHERE i.deleted_at IS NULL AND p.deleted_at IS NULL ORDER BY 1;
SELECT 'intake '||i.name||' status='||ii.status FROM intake_issues ii JOIN issues i ON i.id=ii.issue_id WHERE ii.deleted_at IS NULL AND i.deleted_at IS NULL ORDER BY 1;
SELECT 'page '||name||' access='||access||' archived='||(archived_at IS NOT NULL) FROM pages WHERE deleted_at IS NULL ORDER BY 1;
SELECT 'asset '||entity_type||' '||(attributes->>'name') FROM file_assets WHERE deleted_at IS NULL AND NOT is_deleted ORDER BY 1;
SELECT 'deploy_board '||entity_name||' intake='||(intake_id IS NOT NULL) FROM deploy_boards WHERE deleted_at IS NULL ORDER BY 1;
SELECT 'api_token '||label FROM api_tokens WHERE deleted_at IS NULL ORDER BY 1;
SELECT 'webhook '||url FROM webhooks WHERE deleted_at IS NULL ORDER BY 1;
WITH tables AS (
    SELECT t.table_name,
           bool_or(c.column_name = 'deleted_at') AS soft,
           bool_or(c.column_name = 'is_deleted') AS isdel
    FROM information_schema.tables t
    JOIN information_schema.columns c ON c.table_schema = t.table_schema AND c.table_name = t.table_name
    WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
      AND t.table_name NOT IN ('sessions', 'webhook_logs')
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
COMMIT;
SQL
)
    content=$(dc exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 <<'SQL'
BEGIN TRANSACTION READ ONLY;
SELECT json_build_object(
    'users', coalesce((SELECT json_agg(json_build_object('id', id::text, 'name', CASE WHEN email ~ '^bot_user_[0-9a-f-]+@localhost$' THEN 'bot_user_*@localhost' ELSE email END)) FROM users), '[]'::json),
    'assets', coalesce((SELECT json_agg(json_build_object('id', id::text, 'name', coalesce(attributes->>'name', ''))) FROM file_assets WHERE deleted_at IS NULL AND NOT is_deleted), '[]'::json),
    'pages', coalesce((SELECT json_agg(coalesce(description_html, '')) FROM pages WHERE deleted_at IS NULL), '[]'::json),
    'comments', coalesce((SELECT json_agg(coalesce(comment_html, '')) FROM issue_comments WHERE deleted_at IS NULL), '[]'::json)
);
COMMIT;
SQL
)
    digest=$(printf '%s\n' "$content" | python3 -I -c 'import hashlib, json, sys
d = json.load(sys.stdin)
names = {x["id"]: x["name"] for x in d["users"]}
names.update({x["id"]: x["name"] for x in d["assets"]})
rows = []
for kind, key in (("page", "pages"), ("comment", "comments")):
    for text in d[key]:
        for old, new in names.items():
            text = text.replace(old, new)
        rows.append(kind + " " + text)
rows.sort()
print(hashlib.sha256("\n".join(rows).encode()).hexdigest())')
    listing=$(dc exec -T plane-minio ls -RA /export/uploads)
    {
        printf '%s\n' "$raw"
        printf 'objects %s\n' "$(awk '$0 == "xl.meta" {n++} END {print n+0}' <<< "$listing")"
        printf 'digest rich_content %s\n' "$digest"
        while IFS= read -r folder; do
            rel=${folder#/export/uploads/}
            name=${folder##*/}
            name=$(sed -E 's/^(user-)?[0-9a-f]{32}-//' <<< "$name")
            hash=$(dc exec -T plane-minio sh -c 'MC_HOST_local="http://${MINIO_ROOT_USER}:${MINIO_ROOT_PASSWORD}@127.0.0.1:9000" mc cat "local/uploads/$1"' _ "$rel" < /dev/null | sha256sum | awk '{print $1}')
            printf 'digest object %s %s\n' "$name" "$hash"
        done < <(awk '/:$/ {d = $0; sub(/:$/, "", d); next} $0 == "xl.meta" {print d}' <<< "$listing")
    } | sed -E 's/bot_user_[0-9a-f-]+@localhost/bot_user_*@localhost/g' | LC_ALL=C sort
}

check_expected() {
    local file=$1 pair table want got
    for pair in workspaces:2 projects:6 users:7 project_members:18 workspace_member_invites:2 issues:44 intake_issues:5 deploy_boards:1 file_assets:8 notifications:29 webhooks:2 api_tokens:2 pages:16 objects:8; do
        table=${pair%%:*}
        want=${pair#*:}
        if [[ $table == objects ]]; then
            got=$(awk '$1 == "objects" {print $2}' "$file")
        else
            got=$(awk -v t="$table" '$1 == "count" && $2 == t {print $3}' "$file")
        fi
        [[ $got == "$want" ]] || fail "Fixture count $table is ${got:-missing}, expected $want"
    done
}

case "$action" in
    up)
        if [[ ! -f $env_file ]]; then
            [[ -z $owners ]] || fail "Existing $project containers have no $env_file; restore it, or remove them: docker compose -p $project down -v --remove-orphans"
            [[ ! -e $state ]] || [[ -d $state && -z $(ls -A -- "$state") ]] || fail "New STATE must be empty"
            listeners=$(ss -H -ltn '( sport = :8288 or sport = :8643 )')
            [[ -z $listeners ]] || fail "Ports 8288 and 8643 must be free"
        fi
        mkdir -p -- "$stack"
        chmod 700 -- "$state"
        cp -- "$root"/deployments/cli/community/{docker-compose.yml,variables.env} "$stack/"
        cp -- "$root/hercules/baseline/pin.yml" "$fixture/fixture.yml" "$stack/"
        if [[ ! -f $env_file ]]; then
            secret_key=$(openssl rand -hex 32)
            live_server_secret_key=$(openssl rand -hex 32)
            aws_access_key_id=$(openssl rand -hex 8)
            aws_secret_access_key=$(openssl rand -hex 24)
            postgres_password=$(openssl rand -hex 16)
            rabbitmq_password=$(openssl rand -hex 16)
            openssl rand -hex 24 > "$state/password"
            SECRET_KEY=$secret_key LIVE_SERVER_SECRET_KEY=$live_server_secret_key \
            AWS_ACCESS_KEY_ID=$aws_access_key_id AWS_SECRET_ACCESS_KEY=$aws_secret_access_key \
            POSTGRES_PASSWORD=$postgres_password RABBITMQ_PASSWORD=$rabbitmq_password \
            python3 -I "$root/hercules/baseline/env.py" v1.5.3 "$base" "$stack/variables.env" "$env_file" \
                LISTEN_HTTP_PORT=8288 LISTEN_HTTPS_PORT=8643 WEBHOOK_ALLOWED_HOSTS=hooks.hercules.test AUTHENTICATION_RATE_LIMIT=100/minute
        fi
        trap 'dc stop' EXIT
        trap 'exit 130' INT
        trap 'exit 143' TERM
        start=$SECONDS
        dc up -d
        while :; do
            code=$(curl --noproxy '*' -s --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" || true)
            [[ $code != 200 ]] || break
            (( SECONDS - start < 300 )) || fail "API readiness timed out after 300 s at $base/api/instances/ (last HTTP code ${code:-none})"
            sleep 5
        done
        boot_seconds=$((SECONDS - start))
        for service in web space admin live proxy api worker beat-worker; do
            hosts=(telemetry.plane.so api.github.com)
            case "$service" in api|worker|beat-worker|proxy) hosts+=(hooks.hercules.test docs.hercules.test);; esac
            for host in "${hosts[@]}"; do
                resolved=$(dc exec -T "$service" getent hosts "$host" | awk '{print $1}' | sort -u || true)
                [[ $resolved == 127.0.0.1 ]] || fail "$service $host resolved to '${resolved:-none}', expected 127.0.0.1 only"
            done
        done
        migrator=$(dc ps -a -q migrator)
        hosts=$(docker inspect --format '{{range .HostConfig.ExtraHosts}}{{println .}}{{end}}' "$migrator" | awk 'NF' | sort | paste -sd ' ')
        [[ $hosts == 'api.github.com:127.0.0.1 docs.hercules.test:127.0.0.1 hooks.hercules.test:127.0.0.1 telemetry.plane.so:127.0.0.1' ]] || fail "Unexpected migrator host mappings: $hosts"
        printf 'commit: %s\nboot_s: %s\negress: vendor and hook hosts resolve only to loopback\n' \
            "$(git -C "$root" rev-parse HEAD)" "$boot_seconds" >> "$state/record.txt"
        trap - EXIT INT TERM
        printf 'PASS: fixture ready at %s\n' "$base"
        ;;
    seed|verify)
        # The public loopback URL must be served by this project's running proxy.
        [[ -n $(dc ps -q proxy) ]] || fail "Run up before $action"
        candidate=$(mktemp -- "$state/manifest.XXXXXX")
        trap 'rm -f -- "$candidate" "$candidate.next"' EXIT
        if [[ $action == seed ]]; then
            tag=$3
            previous_tag=$(sed -n 's/^tag: //p' "$state/record.txt" | tail -n 1)
            [[ -z $previous_tag || $previous_tag == "$tag" ]] || fail "STATE was seeded with TAG $previous_tag; run seed $previous_tag, or destroy and seed $tag on a new STATE"
            start=$SECONDS
            SEED_PASSWORD=$(<"$state/password") python3 -I "$fixture/seed.py" "$base" "$tag"
            deadline=$((SECONDS + 120))
            manifest > "$candidate"
            while :; do
                (( SECONDS + 10 <= deadline )) || fail "Fixture manifest did not settle within 120 s"
                sleep 10
                manifest > "$candidate.next"
                if cmp -s -- "$candidate" "$candidate.next"; then break; fi
                mv -- "$candidate.next" "$candidate"
            done
            check_expected "$candidate"
            if [[ ! -f $state/manifest.txt ]]; then
                cp -- "$candidate" "$state/manifest.txt"
            fi
            printf 'tag: %s\nseed_and_settle_s: %s\n' "$tag" "$((SECONDS - start))" >> "$state/record.txt"
        else
            [[ -f $state/manifest.txt ]] || fail "Run seed before verify"
            manifest > "$candidate"
        fi
        diff -u -- "$state/manifest.txt" "$candidate" || fail "FAILED: fixture manifest changed"
        printf 'PASS: fixture matches %s/manifest.txt\n' "$state"
        ;;
    stop) dc stop;;
    destroy)
        dc down -v --remove-orphans
        rm -f -- "$stack"/{docker-compose.yml,variables.env,pin.yml,fixture.yml} \
            "$env_file" "$state"/{password,manifest.txt,record.txt}
        rmdir -- "$stack" "$state"
        ;;
esac
