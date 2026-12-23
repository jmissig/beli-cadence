# beli-cadence

Keep a per-account archive of Beli restaurant snapshots and inspect the
latest venues, rankings, bookmarks and visits in SQLite. Only `auth login` and explicit `--live` operations contact Beli.
Offline imports accept [beli-client](https://github.com/vmenon04/beli) JSON.

## Run from source

Install [uv](https://docs.astral.sh/uv/), then run from the repository root:

```sh
uv sync --locked
uv run --locked beli-cadence --help
uv run --locked beli-cadence source status
```

The project uses Python 3.13 for development. The package requires Python
3.11 or newer. The upstream Python distribution is pinned to `beli-client`
0.2.0, imported as `beli`. No separate upstream CLI installation is needed.

## Account sessions

Local inspection does not require login. If you choose to connect an account,
run the following in a terminal (prefix commands with `uv run --locked` when
running from source):

```sh
beli-cadence auth login --account example
beli-cadence auth status --account example
beli-cadence auth status --account example --format json
```

Login uses the unofficial client and Beli's private API, not an approved
integration. Review [Beli's terms](https://beliapp.com/terms-of-service)
before connecting. Login asks for an email and a hidden password, checks the
signed-in identity, and stores session tokens locally, not your password.
Use a distinct label for each account. Status checks only local token expiry;
it cannot tell whether Beli still accepts a session.

To forget only the local session, use `beli-cadence auth clear --account example --force`.
See [account sessions](docs/auth.md) for storage, scripting, and recovery.

## Cache a snapshot

For a schema v1 cache, run `beli-cadence db migrate --account example` once.
This works offline and requires the original snapshot archive. New databases
start on v2. Preview a pull for a bound account without contacting Beli:

```sh
beli-cadence ingest --account example
beli-cadence ingest --account example --category RES
beli-cadence ingest --account example --category RES --category COF
```

Only add `--live` to authorize a fetch. By default, a live pull discovers and
fetches all categories enabled on the account (same as `--all-categories`).
To pull only specific categories, use `--category` once per category:
restaurants (RES), coffee and tea (COF), bars (BAR), bakeries (BAK), or dessert (DES).
See [snapshot scope and recovery](docs/snapshots.md).

Alternatively, import an existing export. These commands are offline:

```sh
beli-cadence db import /path/to/export.json --account example
beli-cadence db stats --account example
beli-cadence db stats --account example --format json
beli-cadence db import-raw --account example
```

The last command verifies and replays saved snapshots. It does not need a
current session. All cache operations require a previously bound account.

## Query offline

```sh
beli-cadence query venues --account example --locality "San Mateo" --price 2
beli-cadence query rankings --account example --category RES --min-score 8 --limit 10
beli-cadence query bookmarks --account example --cuisine Italian --format json
beli-cadence query visits --account example --venue-id 123
```

Use `--near-lat 37.55 --near-lng -122.31 --radius-meters 2000` for a radius.
Queries combine the latest observation **per category**. Stats describe only
the newest single snapshot. Scores are personal ratings, not predictions.
See [query semantics](docs/queries.md).

## Recommendations

Preview a search or batch below. Add `--live` to a `recs` command to
contact Beli and save a private result. Queries only read saved results.

```sh
beli-cadence recs fetch --account example --locality "San Mateo, CA" --limit 20
beli-cadence recs score --account example --venue-id 123 --venue-id 456
beli-cadence query recommendations --account example --min-score 8
beli-cadence query recommendations --account example --batch --format json
```

Search near a point, including venues on either side of city boundaries:

```sh
beli-cadence recs fetch --account example --near-lat 37.55 --near-lng -122.31 --radius-meters 2000
beli-cadence query recommendations --account example --near-lat 37.55 --near-lng -122.31 --radius-meters 2000
```

Preview the budget for two separate accounts, then read a previously saved pair:

```sh
beli-cadence recs joint --account example --account partner --locality "San Mateo, CA"
beli-cadence query joint --account example --account partner --locality "San Mateo, CA" --confirm-consent
```

Only after both owners agree, add `--confirm-consent --live` to the joint
preview to fetch and score the combined candidates. No combined rating is computed.
For offline scope matching, repeat the original search flags and use
`--page-size` for a nondefault search size. A stale result does not refresh itself.

See [recommendation semantics](docs/recommendations.md) for filters and
the distinction between a prediction and a personal rating.

## Inspect a file

```sh
beli-cadence source inspect /path/to/export.json
beli-cadence source inspect /path/to/export.json --format json
```

Use the installed command above, or prepend `uv run --locked` in the checkout.
Supply a `beli-export/1` JSON file, not CSV, SQLite, or a session file. The
command checks the raw sections against upstream models and reports the export
time and record counts. It does not print names, notes, or warning contents.
A warning count above zero means the export may be incomplete. A zero count
for a section is not proof that the corresponding list is empty in Beli.

## Check local paths

```sh
beli-cadence source status --account example --format json
make show-defaults
```

Status checks which account directories contain a raw folder or SQLite file.
It does not test credentials, open a database, or create missing files.
Without a config, an unfiltered check reports no configured accounts.

The app root defaults to `~/Library/Application Support/beli-cadence` on macOS
and `$XDG_DATA_HOME/beli-cadence` (fallback `~/.local/share/beli-cadence`) on
Linux. Set `BELI_CADENCE_APP_SUPPORT_DIR` to replace the entire root.
`source status --config PATH` overrides only the config file. A minimal
`config.json` for discovering two local account labels looks like this:

```json
{"accounts":{"example":{},"partner":{}}}
```

Keep private files outside this repository. Do not put passwords in this file.

## Build and install

```sh
make check     # Ruff lint, formatting check, offline tests
make build     # source distribution and wheel in dist/
make install   # install the wheel in an isolated uv tool environment
beli-cadence --version
```

Installation places the command in `~/bin` by default. Override `PREFIX`
or `BINDIR` as needed. Put that directory on your PATH.

See the [Swarm consistency checklist](docs/swarm-cadence-consistency.md)
for design targets beyond the current commands.

## Agent skill

Install the CLI first. The [skill](skills/beli-cadence/SKILL.md) is separate.
For a private setup, create `skills/beli-cadence/context.local.md` (gitignored)
with one owner-to-label mapping per line, e.g. `Sam → --account example`.
Keep credentials out. Run `make install-skill` to copy both files.

Alternatively, generate the destination's context without reading the private file:

```sh
make install-skill ACCOUNTS="single-account"  # sole configured account
make install-skill ACCOUNTS="example partner" SKILL_TARGET=codex
```

Targets use the `skills/beli-cadence` directory under `OPENCLAW_HOME`
(default `~/.openclaw`), `CODEX_HOME` (`~/.codex`) or `CLAUDE_CONFIG_DIR`
(`~/.claude`) for `SKILL_TARGET=openclaw` (default), `codex` or `claude`.
Set `SKILLS_DIR` to override the parent skills directory. Use a private
destination. If its context differs, reconcile or move it aside before
reinstalling. Labels do not connect accounts or authorize sharing.
