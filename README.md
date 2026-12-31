# Hercules

Hercules is a self-hosted project management tool for organizing projects and working together. Its core areas are work items, cycles, modules, views, and pages. Its MCP server at `/api/v1/mcp/` lets AI assistants and scripts work with projects and work items.

## Relationship to Plane

Hercules is an independent project modified from Plane Community Edition v1.5.3. It has no affiliation with Plane Software, Inc. See [NOTICE.md](NOTICE.md) for the modification history and attribution.

## Installation

Hercules runs on an existing Plane v1.5.3 Docker Compose installation and uses its database without migrating it. [hercules/existing/](hercules/existing/) has the scripts: `build.sh` builds the images from a commit and `switch.sh` switches the installation between Plane and Hercules. Each script's first lines explain its arguments.

### Worker settings

Two settings decide how many processes serve the API and run background jobs. switch.sh reads both for stock Plane and for Hercules, so switching in either direction keeps them.

| Setting                     | Set in                                  | Default                             | Controls                                                             |
| --------------------------- | --------------------------------------- | ----------------------------------- | -------------------------------------------------------------------- |
| `GUNICORN_WORKERS`          | the installation's `plane.env`          | `1` (also when the line is missing) | API processes; each serves one request at a time                     |
| `CELERY_WORKER_CONCURRENCY` | the installation's `copy.yml`, as below | one per CPU thread                  | background job processes (activity, notifications, exports, imports) |

    services:
      worker:
        environment:
          CELERY_WORKER_CONCURRENCY: "4"

Apply a change with `switch.sh STATE stop` and then `switch.sh STATE hercules` (or `plane`).

Measured on an 8-core, 16-thread host with 2,000 work items:

- One API process uses about 130 MiB under load and serves about 40 requests per second of a read-heavy mix on this host's CPU (an AMD Ryzen 7 5700X), fewer on a slower CPU; busy, it uses about 1.2 CPU threads and adds about 1.5 threads of PostgreSQL work. One person's pages load as fast with 1 process as with 4; four people opening a project at the same moment wait 3.6 s with 1 and 2.6 s with 4. Each process restarts after 1,200 to 2,200 requests, and with only 1 the requests in flight at that moment can fail with 502.
- One background process uses about 56 MiB idle, plus 90 MiB for the parent. A 2,000-item export holds one process for about 4.5 s and up to 160 MiB. With 2 processes a burst of edits is processed a few seconds late; 4 keep up. The default on that host is 16 processes and 1 GB idle.

To size them for a host:

1. `CELERY_WORKER_CONCURRENCY`: 4, or 2 when less than 4 GB of RAM is free for the installation.
2. `GUNICORN_WORKERS`: the busiest minute's API requests divided by 1,200 (a figure for this CPU and a read-heavy mix; divide by less on a slower CPU), rounded up, and at least 2. Count them on the running installation with
   `docker logs --since 24h <project>-api-1 2>&1 | grep '"plane.api.request"' | grep -o '"asctime": "[0-9-]* [0-9:]\{5\}' | sort | uniq -c | sort -rn | head -1`.
3. Keep `GUNICORN_WORKERS` × 2.7 at or below the CPU threads minus 2 when PostgreSQL runs on the same host (× 1.2 when it does not). On a host where that allows fewer than 2, keep 2: the minimum of 2 wins, and this limit only applies above 2.
4. Check memory: about 1 GB for the other services, plus 170 MiB per API process, 60 MiB per background process and 160 MiB per export running at once, plus PostgreSQL, must fit in free RAM without swap. If it does not, lower `CELERY_WORKER_CONCURRENCY` first.

## Local development

Run `./setup.sh` to prepare the local environment and install dependencies. Start the backend with `docker compose -f docker-compose-local.yml up` and the frontend with `pnpm dev`. See [CONTRIBUTING.md](CONTRIBUTING.md) for prerequisites, local URLs, and verification commands.

## Security

To report a vulnerability privately, follow [SECURITY.md](SECURITY.md).

## License

Hercules is licensed under [AGPL-3.0-only](LICENSE.txt). See [COPYRIGHT.txt](COPYRIGHT.txt) for copyright notices.
