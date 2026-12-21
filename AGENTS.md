# Gameplan

Discussions app: Frappe (Python) backend in `gameplan/`, Vue 3 / TypeScript SPA in
`frontend/src/`, served at `/g`.

**Read `VISION.md` before you propose, build or review a change.** It says what
Gameplan accepts and what it resists.

**The code is the source of truth for conventions.** Find the nearest precedent and
copy it. This file covers only what the code cannot tell you, and wins where the two
disagree.

## Naming: product vs schema

New code, UI copy and commit messages say **Space** and **Community**. The schema
keeps the old doctype names; leave them.

- `GP Project` = Space
- `GP Team` = Community

## Where the non-obvious things live

- Boot data: `gameplan/www/g.py`. Endpoints: `gameplan/api.py`, plus document
  methods on the doctype classes.
- Permissions: `gameplan/permissions.py` and the `has_permission` hooks in `hooks.py`.
- Full-text search: `gameplan/search_sqlite.py`, SQLite FTS5 in its own per-site
  file. Its index queue is drained by cron.
- Patches sit next to their doctype in `gameplan/gameplan/doctype/<dt>/patches/`,
  registered in `gameplan/patches.txt`. `gameplan/patches/` is for cross-doctype work.
- Shared UI states: `errorText()` and `fullTimestamp()` in `frontend/src/utils`,
  `LoadError`, `EmptyStateBox` and `NotFound`. A failed load shows `LoadError` with
  Retry, never raw server text.
- UI state screenshots: `frontend/ui-states/` walks one XState machine per flow with
  Playwright and writes a PNG per state. Run one flow at a time; each path wipes its
  Gameplan data. `playwright.config.ts` lists the environment it needs.

## Traps

- **The vendored `./frappe-ui/` is not the version that runs.** Builds and `yarn dev`
  use the npm release pinned in `frontend/package.json`; read
  `frontend/node_modules/frappe-ui/` for library source. `yarn dev:frappe-ui` links
  the submodule instead, for library work only.
- **Cypress (`yarn test`) wipes the entire site**: `resetData` calls
  `gameplan.ui_test_helpers.reset`. `"allow_tests": true` does not mean a site's data
  is disposable. Use a site you know is expendable, and ask the human if unsure.
- **Colour**: Gameplan markup uses gray tokens. The only exceptions are amber in
  `ReactionsDesktop.vue`, `ReactionsMobile.vue` and the `DiscussionRow.vue` unread
  badge, and the orange `UnseenDot.vue`. Colour inside frappe-ui components is the
  library's call, not a precedent.
- **On a SQLite site, backend tests fail while a dev server runs**: both hold the DB
  file. The symptom is many `QueryDeadlockError: database is locked`, never an
  assertion failure. Stop the server or re-run.

## Policy

- Fix a `frappe` or `frappe-ui` bug upstream. A local workaround needs a comment
  naming the upstream PR that removes it.
- Screenshots go in the PR as GitHub attachments, never in the repo, except
  changelog media.
- A change people will notice adds a "What's new" entry in the same PR:
  `frontend/src/changelog/<slug>.md` with `version: unreleased`, in one or two plain
  sentences on what people can now do and where. `frontend/src/data/changelog.ts`
  documents the format. Bug fixes, refactors and polish add none.
- Changelog media is a short clip of the real flow, as `<slug>.mp4` and
  `<slug>.dark.mp4`: neutral gray background, zoomed to the part that changes, about
  2 MB each at 1280 wide, H.264.
- Keep the agent guide in `gameplan/mcp.py` current: most members' assistants cannot
  look methods up, so they rely on it. Update it in the same change when you rename,
  remove or change the arguments of something it names, or add an action assistants
  should use. Give each new whitelisted method a one-line docstring.
- Leave `__version__` in `gameplan/__init__.py` alone: `.github/workflows/release.yml`
  releases every merge to `develop` and commits the version.
- Ship tier: prod

## Environment

Resolve site names and ports per bench.

- Vite dev port is `8080 + (webserver_port - 8000)`, from
  `sites/common_site_config.json`.
- Backend tests: `bench --site <site> run-tests --app gameplan`.
- Cypress needs a dev server plus `allow_tests`, `enable_ui_tests: 1` and
  `developer_mode: 1` in `site_config.json`. `enable_ui_tests` is read through
  `cint`, so `"true"` counts as off. The specs in `cypress/e2e/public/` also need
  `gameplan_public_access_enabled: 1`; set it before starting the server, which caches
  site config for up to a minute.
- Sign in as another user: `bench browse --site <site> --user <u> --sid` (needs
  `developer_mode`). Dev builds add "Switch user" to the account menu when
  `enable_dev_user_switcher: 1`.
