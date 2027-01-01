# Agent Development Guide

## Commands

- `pnpm dev` - Start all dev servers (web:3000, admin:3001, live:3100); the API runs in Docker via `docker-compose-local.yml` on :8000
- `pnpm build` - Build all packages and apps
- `pnpm check` - Run all checks (format, lint, types)
- `pnpm check:lint` - OxLint across all packages
- `pnpm check:types` - TypeScript type checking
- `pnpm fix` - Auto-fix format and lint issues
- `pnpm turbo run <command> --filter=<package>` - Target specific package/app

## Code Style

A bounded poll loop takes its interval as a parameter (see `hercules/fixture/seed.py` and `pause(seconds)`). Semgrep’s `arbitrary-sleep` rule fires on a literal sleep.

- **Imports**: Use `workspace:*` for internal packages, `catalog:` for external deps
- **TypeScript**: Strict mode enabled, all files must be typed
- **Formatting**: oxfmt, run `pnpm fix:format`
- **Linting**: OxLint with shared `.oxlintrc.json` config
- **Naming**: camelCase for variables/functions, PascalCase for components/types
- **Error Handling**: Use try-catch with proper error types, log errors appropriately
- **State Management**: MobX stores live in each app's `store/` folder (`apps/web/store`, `apps/admin/store`); stores shared across apps go in `packages/shared-state`
- **Testing**: All features require unit tests, use existing test framework per package
- **Components**: Primitives come from the published `@makeplane/propel` npm package (`@makeplane/propel/components/*`, `elements/*`, `icons`); composite/app-specific components live in `@plane/blocks` (`packages/blocks`, subpath imports only, e.g. `@plane/blocks/toast`)

## Hercules rules

- **Local tools**: set `TURBO_TELEMETRY_DISABLED=1`, `DO_NOT_TRACK=1`, `NEXT_TELEMETRY_DISABLED=1`, `NPM_CONFIG_UPDATE_NOTIFIER=false` and `pnpm_config_update_notifier=false` for every local tool and the gate. The image Dockerfiles keep Corepack's pnpm in a BuildKit cache (`COREPACK_HOME=/corepack`), so image builds after the first fetch nothing for it.
- **Browser storage**: do not use IndexedDB or service-worker caches; the web app deletes every IndexedDB database at start. localStorage is for UI preferences only, and sign-out clears it with `Clear-Site-Data: "storage"` (SI-6).
- **Work-item embeds**: while Plane v1.5.3 is the restore fallback, embeds are rendered and kept but never created, because Plane's editors drop them. Validate embed attributes only through `isResolvableWorkItemEmbed` in `@plane/utils`.
- **Responsive defaults and overlays**: a default that depends on the window width never writes a stored preference; only the person's own toggle does. An overlay that covers content makes that content inert, moves focus into the overlay and returns it to the opener, or to a fallback when the opener is gone.
- **Known failures**: a commit that removes code retires the entries it resolves in `hercules/checks/known-failures.txt`, one per occurrence.
- **Unsaved text**: typed text survives every way its screen can go away: a link, Back, closing an overlay (Escape or Close), sign-out in this tab or another, session expiry, the root error boundary and the new-version reload. A failed save stays registered after unmount and keeps retrying; the leave confirmation covers every exit that can block. Each exit has a case in `hercules/agent/faults.mjs`.
- **Replays**: before any retry of unsaved or queued work (description save, comment, upload resume, store-now), compare `currentUserId()` from `apps/web/lib/session.ts` with the user recorded when the text became unsaved; for a different user, discard the work and show the account-switch banner.
- **Attachments**: failed uploads are kept as `is_uploaded=False` rows, so every query that lists, counts, expands or exports attachments filters `is_uploaded=True`.
- **Image builds**: `bash hercules/existing/build.sh SHA OUT` builds all five images offline from the committed tree; no wrapper is needed. Before building it checks that the selected builder uses the docker driver and that every base in its `bases` record has its recorded image ID, and fails naming a missing base; it never pulls. The node, caddy builder and caddy bases (`hercules-base/node-index:22-alpine`, `hercules-base/caddy-builder:2.11.7-alpine`, `hercules-base/caddy-index:2.11.4-alpine`) are local images of the indexes pinned in the Dockerfiles' `NODE_IMAGE`, `CADDY_BUILDER_IMAGE` and `CADDY_IMAGE` defaults, passed as plain tags with `--build-arg`; never name a local image by digest, since BuildKit then asks the registry. Backend: the candidate's `manage.py`, `plane`, `templates` and `bin` are copied onto `hercules-base/backend:1e494959c150` (the gated backend runtime), and the build refuses a candidate whose `apps/api/Dockerfile.api`, `pyproject.toml` or `uv.lock` differ from that runtime's commit or that deleted a file under `apps/api`. Proxy, live, web and admin build their Dockerfiles; live, web and admin use the lockfile verification records in `~/.cache/hercules-check/pnpm-verified`. Every build runs behind a dead proxy (predefined proxy build arguments, which keep BuildKit's cache keys), `pnpm install` and `turbo` run with `RUN --network=none`, and the `pnpm fetch` steps get `COREPACK_ENABLE_NETWORK=0` and `NODE_USE_ENV_PROXY=1`. The builder stages' `pnpm add -g turbo` step has only the dead proxy, which Corepack ignores; it stays cached, and a rerun with an empty Corepack cache would download pnpm. The Dockerfiles' defaults stay the pinned registry references, so the CLI installer and compose builds are unchanged. The gate's API test image builds from `hercules-base/uv-index:0.12.21` and `hercules-base/python-index:3.12.5-alpine` the same way (the API lane fails if either is missing), and its tests and the baseline stack run with masquerade off. A step that needs something uncached fails and names `build.sh --refresh`, the only networked build. It is untested: the W8 dependency refresh verifies it first. It uses the stock base references; run it only after a lockfile, base image or package-step change, and only where network access is approved. A new devDependency changes the pruned lockfiles of `apps/web`, `apps/admin` and `apps/live`; check that pnpm verifies each offline («passes supply-chain policies») before building. The live image ships production dependencies only, so code it runs must not import a devDependency.
- **Lazy components**: a lazy-loaded component gives every consumer of it a pending state and a chunk-failure state inside its own error boundary with Retry (see `apps/web/components/editor/lazy-editor.tsx`), and never reloads the page while any text is unsaved.
- **Paginated lists**: `OffsetPaginator` selects a page's ids first and annotates only those rows. Take that path only where a page's rows equal its ids; a filter on two values of a many-valued relation, or a sort across one, keeps stock's slice (`apps/api/plane/utils/paginator.py`).
- **Dates in tests**: tests never use a fixed calendar date where today matters (a cycle's current or upcoming state, an overdue item); compute dates from today, as `day(offset)` in `apps/api/plane/tests/contract/mcp/test_cycles.py` does.
- **Mutation images**: build a mutated image with `docker run --pull never --network none` on the gated image, then `docker container commit`; never a Dockerfile naming a local image, since BuildKit then asks the registry.
- **Translation keys**: new keys use dotted kebab-case segments that pass Semgrep's key-format rule (`common.actions.go-back`, not `common.go_back`). To reuse an existing translation under a passing name, add an alias key with the same text in all 22 locales.
- **Waits in browser walks**: a walk waits for the event it asserts (`until()` in `hercules/agent/faults.mjs`), never a fixed delay. A fixed sleep stays only for one of two reasons, named first in its `// kept:` note: `window` (the assertion is that nothing happens in the window) or `no marker` (the precondition has no observable marker to wait for). The interval or ceiling of a bounded wait is marked `// poll:`. `hercules/checks/test.sh` refuses any other sleep and any `kept:` note without one of the two reasons.
- **Lint on changed files**: the gate's `lint-diff` check runs `oxlint --deny-warnings` on every file a Hercules commit added, changed or renamed since the base, as the pre-commit hook does, so a commit made without the hook cannot pass the gate with new warnings. Commits reachable from the `upstream` remote or an `upstream-*` tag are Plane's and are not linted, so a merge or rebase of upstream does not fail on upstream's warnings. Its record line names any lint config changed and any disable comment added in the range. The pre-push hook requires every check of the record ok and reads records only from `~/.local/state/hercules/checks`.

## Backend dependencies (uv)

`apps/api` dependencies are managed with [uv](https://docs.astral.sh/uv/): declared in `apps/api/pyproject.toml`, pinned in `apps/api/uv.lock` (commit both). Groups: `dev` and `test` (installed by default; they use `psycopg-binary`), `production` (gunicorn + the source-built `psycopg-c`; production image and migration-check only). Lint config lives in `apps/api/ruff.toml`.

- uv must be exactly the `required-version` in `apps/api/pyproject.toml` (`uv self update <version>`); bump it together with the uv image in both Dockerfiles
- Set up a local env: `cd apps/api && uv sync`
- Inside the dev/test containers, always pass `--inexact` (`uv sync --inexact`): uv targets the image's system Python there, and an exact sync would uninstall pip
- Add/upgrade a dependency: `uv add <pkg>==<version>` (or `--group test`/`--group dev`), or edit `pyproject.toml` and run `uv lock`
- Run tools: `uv run python manage.py ...`, `uv run ruff check .`

## Migrations

- Generate migrations with `uv run python manage.py makemigrations <app> -n <name>`. The command also rewrites `apps/api/migrations_lockfile.txt`; commit it with the migration and never edit it by hand
- A merge conflict in the lockfile means another PR added a migration to the same app first: rebase on `main`, delete your migration, and run `makemigrations` again
- Hercules adds no migrations, so Plane v1.5.3 can keep running on the same database. The gate’s `migrations` check fails any model change that would need one.

## Backend tests (Docker)

Run standalone unit suites (`pnpm turbo run test`) away from image builds. The `@plane/blocks` tests time out under build load (flake HERC-UNIT-001).

The Django/pytest suite for `apps/api` runs in an isolated stack defined by `docker-compose-test.yml` at the repo root.

Prereq (once): `./setup.sh` — generates `apps/api/.env` from `.env.example`.

- Full suite: `docker compose -f docker-compose-test.yml up --build --abort-on-container-exit --exit-code-from api-tests`
- Subset: `docker compose -f docker-compose-test.yml run --rm --build api-tests pytest -m unit`
- Teardown: `docker compose -f docker-compose-test.yml down -v`

See `apps/api/tests/RUNNING_TESTS.md` for the full walkthrough and troubleshooting; see `apps/api/plane/tests/TESTING_GUIDE.md` for test conventions and fixtures.

## Translations

Strings live in `packages/i18n/src/locales/<lang>/<namespace>.json`; `en` is the source of truth and every locale must have the same keys. Run `pnpm --filter=@plane/i18n sync:check` (CI runs it with `--ci`).

### Hardcoded strings

`pnpm --filter=@plane/i18n check:hardcoded` fails a PR that adds user-facing strings bypassing `t()` in `apps/web`, `apps/admin` or `packages/*` (JSX text, attributes such as `placeholder`/`title`/`label`, and object props such as `title`/`message`/`description`). It compares the PR's changed files, taken together, with their versions on the base branch, so existing strings, moved or renamed files and removed strings never fail it. Rewording an existing hardcoded string counts as adding one.

- For a string that must not be translated (a standalone product name such as `Wiki` or `Argus`, code samples), add `// i18n-ignore: <reason>` on the same line or on a comment-only line directly above (inside JSX children use `{/* i18n-ignore: <reason> */}`: a bare `//` there is text that renders on screen, and the check does not honour it). A marker covers one string: on a line with several, it covers none, so put each string that must not be translated on its own line. A product name inside a sentence still goes through `t()`; keep the product name untranslated in every locale. The reason is required: a marker without one is not honoured.
- For a string that should be translated but cannot be in this PR (a hotfix, copy that is not final), a maintainer adds the `i18n-hardcoded-ok` label. The check then lists the new strings as a warning and passes. Do not use `i18n-ignore` for this: it hides the string from the cleanup report.
- `pnpm --filter=@plane/i18n hardcoded:check` prints the remaining hardcoded strings by package.

## Pull requests

Open PRs against `main`. New `.py`, `.ts` and `.tsx` files need the `COPYRIGHT.txt` header (checked by the gate’s `headers` lane).
