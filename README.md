# Hercules

Hercules is a self-hosted project management tool for organizing projects and working together. Its core areas are work items, cycles, modules, views, and pages. Its MCP server at `/api/v1/mcp/` lets AI assistants and scripts work with projects and work items.

## Relationship to Plane

Hercules is an independent project modified from Plane Community Edition v1.5.3. It has no affiliation with Plane Software, Inc. See [NOTICE.md](NOTICE.md) for the modification history and attribution.

## Installation

Hercules runs on an existing Plane v1.5.3 Docker Compose installation and uses its database without migrating it. [hercules/existing/](hercules/existing/) has the scripts: `build.sh` builds the images from a commit and `switch.sh` switches the installation between Plane and Hercules. Each script's first lines explain its arguments.

## Local development

Run `./setup.sh` to prepare the local environment and install dependencies. Start the backend with `docker compose -f docker-compose-local.yml up` and the frontend with `pnpm dev`. See [CONTRIBUTING.md](CONTRIBUTING.md) for prerequisites, local URLs, and verification commands.

## Security

To report a vulnerability privately, follow [SECURITY.md](SECURITY.md).

## License

Hercules is licensed under [AGPL-3.0-only](LICENSE.txt). See [COPYRIGHT.txt](COPYRIGHT.txt) for copyright notices.
