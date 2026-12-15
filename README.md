# beli-cadence

Inspect a local [beli-client](https://github.com/vmenon04/beli) JSON export
without signing in to Beli. This is the first step toward an offline,
per-account restaurant cache. Only `auth login` contacts Beli.
Restaurant fetching, import, and SQLite queries are not implemented yet.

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
