# Notice of modification

Hercules is an independent project management tool, not affiliated with or endorsed by Plane Software, Inc.

Hercules is a modified version of Plane Community Edition v1.5.3, Copyright (c) 2023-present Plane Software, Inc. and contributors. Both are licensed under the GNU Affero General Public License version 3 only. See [LICENSE.txt](./LICENSE.txt) and [COPYRIGHT.txt](./COPYRIGHT.txt).

The unmodified source is commit `940e27cb8a31c153d9a96cc17934235c0149c9c8` of https://github.com/makeplane/plane, tagged `upstream-v1.5.3` in this repository. This repository keeps Plane's history up to that commit unchanged.

## Changes

- 2026-12-24: Removed the upstream GitHub Actions workflows (`.github/workflows/`) and the upstream `CODEOWNERS` file. Added this notice.
- 2026-12-25: Added the agent service: versioned MCP tools for work items, pages, modules, cycles and saved views at /api/v1/mcp/, with a local stdio adapter in hercules/mcp/. Existing APIs are unchanged.

Each later change is listed here with its date; the commit history has the details.
