# Notice of modification

Hercules is an independent project management tool, not affiliated with or endorsed by Plane Software, Inc.

Hercules is a modified version of Plane Community Edition v1.5.3, Copyright (c) 2023-present Plane Software, Inc. and contributors. Both are licensed under the GNU Affero General Public License version 3 only. See [LICENSE.txt](./LICENSE.txt) and [COPYRIGHT.txt](./COPYRIGHT.txt).

The unmodified source is commit `940e27cb8a31c153d9a96cc17934235c0149c9c8` of https://github.com/makeplane/plane, tagged `upstream-v1.5.3` in this repository. This repository keeps Plane's history up to that commit unchanged.

## Changes

- 2026-12-24: Removed the upstream GitHub Actions workflows (`.github/workflows/`) and the upstream `CODEOWNERS` file. Added this notice.
- 2026-12-25: Added the agent service: versioned MCP tools for work items, pages, modules, cycles and saved views at /api/v1/mcp/, with a local stdio adapter in hercules/mcp/. The existing REST API is unchanged by this addition.
- 2026-12-25: Added file tools to the agent service: verified uploads (size and sha256 checked before an upload is finished, which happens once), file metadata, image content, short-lived download links, attachment listing, and images and work-item links inside page and work-item text.
- 2026-12-25: Work-item embeds (issue-embed-component) in page and work-item HTML are no longer removed when saved through the API.
- 2026-12-25: Fixed page version history, which upstream v1.5.3 never recorded because of an attribute error.
- 2026-12-25: In the web app, a page version's Restore action stays disabled until that version has loaded, so restoring can no longer replace the page with empty content.
- 2026-12-25: Removed usage telemetry (the scheduled instance-metrics push and its OpenTelemetry dependencies), the release check against api.github.com, the Scout APM agent and the admin telemetry settings. Schedule rows in the database for tasks Hercules does not have are skipped and left unchanged for Plane. The What's new panel no longer loads Plane's changelog.
- 2026-12-26: Removed the AI features: the AI assistant endpoints with their OpenAI, Anthropic and Gemini providers and the openai dependency, the admin AI settings page, the AI buttons in the work-item description and the page editor's unused AI menus. AI settings stored in the database are left unchanged for Plane.
- 2026-12-26: Removed the paid-plan prompts from the web app: the billing and plans page, the active-cycles upgrade page, the edition and upgrade badges, the plan upgrade dialogs and the Contact sales menu item.
- 2026-12-26: Removed the unused importer and integration code (Jira, GitHub and Slack) and the Unsplash cover-image search and the admin image library settings; new workspaces' sample project no longer gets an Unsplash cover. GitHub, GitLab, Gitea and Google sign-in, webhooks and exports are unchanged. Stored settings and covers are left unchanged for Plane.
- 2026-12-26: Removed Stickies: the stickies page, the home widget, the sidebar item and the stickies API. Stored stickies are left unchanged for Plane.
- 2026-12-26: Removed the Analytics dashboards: the workspace Analytics pages, the analytics dialogs in the cycle, module and work-item headers, analytics export and their API endpoints. Cycle and module progress charts are unchanged. Saved analytic views are left unchanged for Plane.
- 2026-12-26: Removed public publishing: the Spaces app and service, the public board API, the project and view Publish controls, the comment public and private switch and the Spaces sign-in endpoints. Links to published boards and views under `/spaces/` (including public intake forms), public board API links under `/api/public/anchor/`, and links under `/auth/spaces/` (including emailed password resets) stop working on Hercules. Publishing settings stored in the database are left unchanged for Plane.
- 2026-12-26: Removed Intake: the intake queue, the project Intake setting, the intake API endpoints and the scheduled unsnooze job. Existing intake requests, their attachments and links to accepted work items are left unchanged for Plane.
- 2026-12-26: Removed the Spaces settings SPACE_BASE_URL and SPACE_BASE_PATH. Hercules no longer trusts that origin for signed-in requests, cross-origin requests or redirects, and /api/instances/ no longer returns space_base_url. Stock Plane keeps reading them.
- 2026-12-26: Removed the links to Plane's website, documentation, forum, GitHub, status page, changelog and legal pages, the Star on GitHub buttons, the customer logos on the sign-in screens, the marketing consent in onboarding, the Plane-hosted images, icons and fonts in emails, the unused Django HTML templates, the optional Swagger UI and ReDoc pages that loaded scripts from a CDN, and the Plane-hosted images in new workspaces' sample project. Opening an email or a new workspace's sample items no longer contacts Plane's servers.
- 2026-12-27: Renamed the product to Hercules with its own icon, colours and wording in the web app, the admin, emails, page titles, app manifests and documentation. The light, dark and high-contrast themes keep their names and stored values; their colours now meet WCAG 2.2 AA for text, control borders and focus. Code and copyright notices from Plane are unchanged.
- 2026-12-27: Features removed earlier keep their stored rows for a return to Plane. Hercules reads them only where needed to keep them safe: the instance settings API leaves out the stored AI and Unsplash keys, the home preferences API refuses the stored Stickies preference, search leaves out Intake requests, a stored Intake notification opens a short explanation, sidebar reordering keeps the stored positions of hidden entries, and stored publishing settings are not shown or changed.
- 2026-12-27: The emoji picker loads its emoji data from the Hercules web app instead of a CDN; the web image ships `emojibase-data` 17.0.0 (MIT License, Copyright (c) 2017-2019 Miles Johnson) for it. New callouts and new workspaces' sample content no longer store emoji image URLs.

Each later change is listed here with its date; the commit history has the details.
