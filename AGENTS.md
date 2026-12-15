# AGENTS.md — beli-cadence

Build a small, local-first CLI for caching and querying a person's own Beli
rankings, notes, visits, Want to Try list, and Beli's personalized restaurant
recommendations. A question about dinner should work from cached data even
when Beli is unavailable or the session has expired.

## Project posture and current state

**Early exploration.** The Python package supports account login, local
session management, source status, and export inspection. See README.md for
shipped commands and [the auth contract](docs/auth.md) for identity and
persistence rules. See [snapshots](docs/snapshots.md) before changing ingest,
raw replay, or SQLite stats. Use [query semantics](docs/queries.md) for
schema v2, current category selection and evidence filters.
Simplify freely while exploring. Once real archives or scripts depend on a
format, plan for recovery or migration before changing it.

Keep Beli read-only. This is not a replacement Beli app, a general restaurant
SDK, a live MCP server, or a homegrown recommendation engine. Query Beli's
own predictions; leave final judgment and cross-source comparisons to people
and downstream tools.

## Sibling and upstream

- **Sibling:** [swarm-cadence](https://github.com/jmissig/swarm-cadence).
  Use the [consistency checklist](docs/swarm-cadence-consistency.md) and
  consult Swarm's AGENTS.md and README for account selection, local storage,
  command names, output, and offline testing. Match behavior where the tasks
  match. Don't port its Swift implementation or assume check-in history and
  ranked lists have the same update semantics.
- **Upstream:** [vmenon04/beli](https://github.com/vmenon04/beli) publishes
  [beli-client](https://pypi.org/project/beli-client/) (Python import: `beli`).
  Use Python directly with a locked dependency and an isolated environment.
  No Swift launcher, shelling out to the upstream CLI, or vendored fork by
  default. Check the pinned version's behavior before relying on it.
- Keep upstream authentication, fetches, response types, and warnings behind
  a small adapter. We own account selection, snapshots, import integrity,
  SQLite queries, and CLI output. A local import or query must not need a
  working Beli login.
- The client is unofficial. Review Beli's terms and get explicit authorization
  for live access. Prefer supplied exports when available. Keep initial reads
  bounded and refreshes occasional and explicit. Stop on access denial or
  throttling; never work around restrictions or silently schedule polling.

## One checkout per account

- Resolve `--account` before reading credentials or opening a store. Allow
  omission only for a single unambiguous configured account. Never choose the
  first account, hard-code a person, or silently combine accounts.
- Under one overridable app-data root, keep each `accounts/<account>/`
  directory independent: session, raw snapshots, SQLite database, and refresh
  state. Use owner-only permissions. Keep credentials, exports, and personal
  data out of git, logs, diagnostics, and test fixtures.
- Keep login in memory until identity checks pass. Use only the selected
  account’s private session for later reads. Prevent fallback to shared
  credentials from the environment or the upstream default session. Bind the
  local label to a verified Beli user ID; reject mismatches before saving data.
  Never silently rebind an account.

## Evidence and refreshes

Beli is authoritative for current remote state. Preserve dated source exports
without credentials as the local record of what was observed. Make SQLite
rebuildable from those snapshots, with explicit schemas and idempotent imports.

- A new ranking can move old entries. Reconcile complete lists by stable IDs
  within each account and category, not by rank, name, or a latest-visit cursor.
  Preserve prior observations. A changed rank alone does not prove a new visit.
- Distinguish an empty list from a failed fetch. Upstream can return an export
  with warnings and empty optional sections. If bookmarks failed, retain the
  last good Want to Try list and report it as stale, not cleared.
- Validate before publishing a snapshot. Apply replacements transactionally.
  Report fetch time, import time, latest visit, and coverage separately.
  Don't treat a bookmark as a visit or a Beli score as a Swarm check-in.

## Recommendation queries

See [recommendation semantics](docs/recommendations.md) for the two fixed
read operations, cache selection, and score interpretation.

Support discovery beyond the account's own lists: a venue can be recommended
without a visit, ranking, or bookmark. Also support looking up Beli's prediction
for a particular venue. Neither workflow should require inventing activity.

- Keep venue identity separate from account-specific observations. Never merge
  a Beli prediction, a personal rating, and the community average into one score.
- Preserve account, venue ID, observation time, request scope (area, category,
  filters), source ordering, and whether Beli indicated personalization. An
  unknown or unavailable score is not zero. Never reuse another account's score.
- Keep live discovery explicit and bounded, separate from routine history
  ingestion. Offline queries should show scope and age, distinguishing a cache
  miss from a search that returned no results.

## CLI conventions

- Use `auth` for credentials, `ingest` for an explicit remote pull, and
  `db import` for local files. Keep `status` and `query` local and read-only.
  Add verbs only as workflows need them.
- Default to compact human output. Keep `--format json` stdout machine-readable;
  send progress and diagnostics to stderr. Show account, filters, freshness,
  and missing coverage where relevant.
- Offer scriptable alternatives to interactive setup. Never prompt in JSON,
  non-TTY, or non-interactive mode. Keep secrets out of command arguments.

## Validation and project hygiene

- Use `uv sync --locked`, `make check` (Ruff and pytest), and `make build`
  (sdist and wheel). Exercise `uv run --locked beli-cadence --help` and the
  affected commands with a temporary `BELI_CADENCE_APP_SUPPORT_DIR`.
- Test offline with synthetic fixtures, injected clients, and temporary roots.
  Cover two accounts, wrong identities, expired sessions with ambient credentials,
  replay, reordered rankings, partial exports, and interrupted imports. Check
  human and JSON output on both success and failure.
- Routine verification must not touch operator data, live accounts, installed
  tools, or scheduled jobs. Install, publish, and external writes require an
  explicit request.
- Keep practical usage in README.md, active work in TODO.md, and
  detailed contracts in focused docs. Update tests and contracts with behavior.
  Keep this file for durable decisions, not a running implementation log.

## Before every push

Review TODO.md against the full outgoing change set, not just the last commit.
Remove completed items, update partially finished work, and capture concrete
follow-ups. Include any needed backlog edits in the same push. If the backlog
is already current, leave it unchanged. Keep completed history in git, not here.
