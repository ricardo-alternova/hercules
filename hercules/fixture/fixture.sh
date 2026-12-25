#!/usr/bin/env bash
# Copyright (c) 2026 the Hercules contributors
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: fixture.sh STATE up|seed TAG|verify|stop|destroy
# STATE is a dedicated directory outside the checkout. Keep it and use stop to retain the fixture.
# Needs Linux (ss, flock, GNU realpath), Docker Compose, python3, openssl and curl.
set -euo pipefail
umask 077

fail() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage='Usage: fixture.sh STATE up|seed TAG|verify|stop|destroy'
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
[[ -z $owners || $owners == "$stack" ]] || fail "$project already belongs to $owners"
[[ $action == up || -f $env_file ]] || fail "Run up with this STATE first"

dc() (
    while IFS== read -r key _; do
        if [[ $key =~ ^[A-Z][A-Z0-9_]*$ ]]; then unset "$key"; fi
    done < "$stack/variables.env"
    docker compose -p "$project" --env-file "$env_file" \
        -f "$stack/docker-compose.yml" -f "$stack/pin.yml" -f "$stack/fixture.yml" "$@"
)

manifest() {
    dc exec -T plane-db psql -h /var/run/postgresql -w -U plane -d plane -XqtA -v ON_ERROR_STOP=1 <<'SQL' |
BEGIN TRANSACTION READ ONLY;
SELECT 'workspace '||slug||' '||name FROM workspaces ORDER BY 1;
SELECT 'project '||w.slug||' '||p.identifier||' '||p.name||' network='||p.network||' intake='||p.intake_view FROM projects p JOIN workspaces w ON w.id=p.workspace_id ORDER BY 1;
SELECT 'user '||email FROM users ORDER BY 1;
SELECT 'ws_member '||w.slug||' '||u.email||' '||m.role FROM workspace_members m JOIN workspaces w ON w.id=m.workspace_id JOIN users u ON u.id=m.member_id ORDER BY 1;
SELECT 'proj_member '||p.identifier||' '||u.email||' '||m.role FROM project_members m JOIN projects p ON p.id=m.project_id JOIN users u ON u.id=m.member_id ORDER BY 1;
SELECT 'invite '||w.slug||' '||i.email||' '||i.role||' accepted='||i.accepted FROM workspace_member_invites i JOIN workspaces w ON w.id=i.workspace_id ORDER BY 1;
SELECT 'issue '||p.identifier||'-'||i.sequence_id||' '||i.name||' archived='||(i.archived_at IS NOT NULL) FROM issues i JOIN projects p ON p.id=i.project_id ORDER BY 1;
SELECT 'intake '||i.name||' status='||ii.status FROM intake_issues ii JOIN issues i ON i.id=ii.issue_id ORDER BY 1;
SELECT 'page '||name||' access='||access||' archived='||(archived_at IS NOT NULL) FROM pages ORDER BY 1;
SELECT 'asset '||entity_type||' '||(attributes->>'name') FROM file_assets ORDER BY 1;
SELECT 'deploy_board '||entity_name||' intake='||(intake_id IS NOT NULL) FROM deploy_boards ORDER BY 1;
SELECT 'api_token '||label FROM api_tokens ORDER BY 1;
SELECT 'webhook '||url FROM webhooks ORDER BY 1;
SELECT format('SELECT %L || count(*) FROM public.%I', 'count ' || table_name || ' ', table_name)
FROM information_schema.tables
WHERE table_schema='public' AND table_type='BASE TABLE' AND table_name NOT IN ('sessions', 'webhook_logs')
ORDER BY table_name
\gexec
COMMIT;
SQL
        sed -E 's/bot_user_[0-9a-f-]+@localhost/bot_user_*@localhost/g' | LC_ALL=C sort
    local listing
    listing=$(dc exec -T plane-minio ls -RA /export/uploads)
    printf 'objects %s\n' "$(awk '$0 == "xl.meta" {n++} END {print n+0}' <<< "$listing")"
}

case "$action" in
    up)
        if [[ ! -f $env_file ]]; then
            [[ -z $owners ]] || fail "Existing $project containers require their original environment file"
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
            code=$(curl -s --max-time 2 -o /dev/null -w '%{http_code}' "$base/api/instances/" || true)
            [[ $code != 200 ]] || break
            (( SECONDS - start < 300 )) || fail "API readiness timed out after 300 s at $base/api/instances/ (last HTTP code ${code:-none})"
            sleep 5
        done
        boot_seconds=$((SECONDS - start))
        for service in web space admin live proxy api worker beat-worker; do
            hosts=(telemetry.plane.so api.github.com)
            case "$service" in api|worker|beat-worker|proxy) hosts+=(hooks.hercules.test);; esac
            for host in "${hosts[@]}"; do
                resolved=$(dc exec -T "$service" getent hosts "$host" | awk '{print $1}' | sort -u)
                [[ $resolved == 127.0.0.1 ]] || fail "$service $host resolved to '${resolved:-none}', expected 127.0.0.1 only"
            done
        done
        migrator=$(dc ps -a -q migrator)
        hosts=$(docker inspect --format '{{range .HostConfig.ExtraHosts}}{{println .}}{{end}}' "$migrator" | awk 'NF' | sort | paste -sd ' ')
        [[ $hosts == 'api.github.com:127.0.0.1 hooks.hercules.test:127.0.0.1 telemetry.plane.so:127.0.0.1' ]] || fail "Unexpected migrator host mappings: $hosts"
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
            [[ -z $previous_tag || $previous_tag == "$tag" ]] || fail "STATE was seeded with TAG $previous_tag"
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
