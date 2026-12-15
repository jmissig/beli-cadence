# Consistency with swarm-cadence

An operator who knows Swarm should know how to select a Beli account, check
what is cached, refresh it deliberately, and inspect the result offline.

Baseline: [swarm-cadence at 650cae0](https://github.com/jmissig/swarm-cadence/tree/650cae0).
These are **design and acceptance checks**, not available commands. Check a
box only after verifying the behavior. Conditional items apply only when the
corresponding feature is useful; they are not a request to port every verb.

## First-run walkthrough

Proposed interface for two synthetic accounts. Login and ingest are the only
network steps here. Exercise this sequence with a fake client, not real accounts.

```sh
beli-cadence --version
beli-cadence source status
beli-cadence auth login --account default
beli-cadence auth login --account partner
beli-cadence auth status --account partner
beli-cadence ingest --account partner --format json
beli-cadence db stats --account partner
beli-cadence query venues --account partner --format json
```

- [ ] A clean machine can run help, version, and local status without a login,
  network call, prompt, or creation of config or database files.
- [ ] The second login preserves the first account and unrelated settings.
  Ingest for `partner` leaves `default` untouched. Omitting the account on an
  ambiguous evidence read fails with a useful hint, not a combined answer.
- [ ] Disconnect the network and expire both sessions. Stats and queries still
  work, reporting the last known coverage without attempting to authenticate.

## Account and storage contract

Compare Swarm's `docs/operations-and-query-semantics.md`, `AppSupportDefaultsTests`,
`SetupAuthTests`, and `AccountIsolationTests`.

- [ ] Use exact account keys in `config.json` under `accounts`. Accept arbitrary
  safe labels, not a fixed list of people. Reject path traversal, aliases that
  collide on disk, and ambiguous environment mappings before any writes.
- [ ] Allow a sole configured account for routine reads. Prompt humans to choose
  or add a label on setup; require explicit scope for unattended first login.
  Clearing auth requires confirmation and leaves cached data intact.
- [ ] Use `~/Library/Application Support/beli-cadence` on macOS and
  `$XDG_DATA_HOME/beli-cadence` (fallback `~/.local/share/beli-cadence`) on Linux.
  Keep config and data under the same root. Never reuse Swarm's directory.
- [ ] `BELI_CADENCE_APP_SUPPORT_DIR` replaces the whole root. Explicit
  `--config`, `--db`, `--raw-dir`, and `--out` override only their respective
  paths. A path override never waives account identity checks.
- [ ] Isolate `accounts/<account>/raw/`, `beli-cadence.sqlite`, session and run
  state per account. Unlike Swarm's token config, give the Python client an
  explicit private session file. A missing or expired session must not select
  another login through upstream environment variables or a shared default.

## Commands and output

Compare Swarm's `SwarmCadenceCommand.swift`, `OutputRendering.swift`, and
`SourceStatusTests`. Prefer the same names when the behavior really matches.

- [ ] Offer concise top-level verbs, grouped help, representative examples,
  subcommand help, and `--version`. Keep the common path visible before advanced
  options. Do not add a legacy alias solely because Swarm has one.
- [ ] `auth status` reports credential readiness, not live validity.
  `source status` lists configured scopes and path presence, optionally filtered
  by account, without scanning raw files or opening SQLite. `db stats` reads
  stored counts and freshness. None should repair or refresh anything.
- [ ] If needed, `source probe` validates locally by default; `--live` explicitly
  tests bounded access without importing. Keep `raw fetch` for capture alone,
  `ingest` for collection plus import, and `db import-raw` for offline replay.
  Use a separate local file import for supplied exports.
- [ ] Human setup can prompt; provide an equivalent one-shot path without
  secrets in argv. Non-TTY input, `--non-interactive`, `--no-input`, and
  `--format json` never prompt, including when inputs are missing.
- [ ] Support `--format auto|text|json`. Keep text compact. Send stable JSON
  alone to stdout in JSON mode, diagnostics to stderr. Redact credentials
  and avoid dumping private payloads in errors or ingest summaries.
- [ ] Match the basic exit convention: 0 success/help, 2 usage errors,
  1 operational failure. Test partial and blocked runs explicitly; document
  their exit codes and machine-readable statuses rather than relying on prose.

## Import integrity and freshness

Compare Swarm's `RawFetchTests`, `DatabaseImportTests`, `IngestUpdateTests`,
`SyncStateTests`, and `EvidenceCorrectnessTests`.

- [ ] Preserve source bytes and a redacted manifest before normalization.
  Identify artifacts by account, adapter and SHA-256, not filename. Record
  observations and runs separately: identical bytes can be seen twice.
- [ ] Verify identity, shape, byte count and hash before import. Reject a
  wrong-account file even with a plausible filename. For exports with no
  verifiable owner, require explicit attribution and retain that uncertainty.
- [ ] Replay offline into an empty SQLite store. Replaying twice must not
  duplicate rows. A bad import or interruption leaves the previous good
  data readable. Preserve stable IDs and provenance through migrations.
- [ ] Bound each pull, expose its scope, and report updated, unchanged,
  partial, blocked, or failed outcomes. No hidden backfill, timer, or
  automatic retry loop. Never turn a local read into a fetch.
- [ ] Separate last attempt, last successful check, `last_fetched_at`,
  `last_imported_at`, and latest observed visit. An unchanged check can be
  fresh; an offline replay is not a source check. Report unknown or partial
  historical coverage separately from successful completion of this run.

**Beli exception:** Swarm can stop on a known check-in. Beli can change ranks,
scores, notes, or bookmarks without adding a place. Compare snapshots by stable
identity within each category. Test an old entry moving, a note edit, a removed
bookmark, and a failed bookmark fetch. Only a complete, validated replacement
can establish removal. Keep the last good section and disclose its age when
upstream reports a warning. Do not copy Swarm's page sizes or polling schedule.

## Evidence queries, when supported

- [ ] Prefer `query venues` and `query visits` for equivalent facts. Expose
  rankings and Want to Try separately. A saved place is not a visit; a rank
  is category-relative. Do not manufacture visit counts from ratings.
- [ ] Include account, effective filters, bounds, coverage, stable IDs, total
  matches and returned count. Summary and drill-down must select the same
  records before output limits. Keep ordering deterministic.
- [ ] Keep factual locality distinct from radius and named areas. If supported,
  align `--locality`, `--near-lat`, `--near-lng`, `--radius-meters`, and `--area`.
  Do not silently join Beli and Swarm venues on a shared name.
- [ ] Distinguish local visit dates from UTC instants and observation times.
  Align `--date` versus `--from`/`--to` semantics where precision permits.
  Do not invent timestamps for date-only evidence.
- [ ] Keep annotations separate from source facts if added. Leave cadence,
  and comparison features out until a concrete need exists.
- [ ] Beli-specific: query cached personalized recommendations by area and
  by venue, including places outside the account's own lists. Verify two
  accounts can have different predictions for the same place, and distinguish
  a missing score, an empty result, and an area never fetched.

## Packaging and verification

Compare Swarm's Makefile, README, skills, and `CommandIsolationTests`.

- [ ] Offer `make build`, `make test`, `make show-defaults`, and `make install`.
  Match `~/bin`, `PREFIX`, and `BINDIR` conventions. Show the same effective
  paths as runtime. Keep release/version reporting consistent with package
  metadata. Use a locked Python environment, not a Swift build or global pip.
- [ ] If shipping a config example, keep it synthetic and never overwrite an
  existing config. If shipping a skill, support `make install-skill` with
  `ACCOUNTS`, single-account mode, `SKILL_TARGET`, and `SKILLS_DIR`. Keep skill
  installation separate from CLI installation and routine tests.
- [ ] Inject paths, environment, clock, client, TTY, input and output per
  invocation. Test nested or successive invocations for isolation. Use only
  fixtures and temporary roots. Check human and JSON success and failure paths.
- [ ] Keep README focused on install, first run, and useful examples. Record
  precise command, schema, coverage and recovery semantics in focused docs
  with tests. Document platform support only after verifying it.
