# Account snapshots and recovery

## Inputs

`ingest --account LABEL` reports the request budget and local session state
only. With `--live`, fetch identity and notes once each, plus one rankings
and one bookmark read per selected category. By default (or with
`--all-categories`), one settings read discovers the account's enabled
categories (up to five; 13 reads total at most). An unknown or empty discovery
result fails the pull. Explicit `--category` flags skip discovery and are
deduplicated; `--category RES` takes four reads. One token refresh
is allowed if required. No host discovery, retries, venue-specific requests
or page traversal. Stop on HTTP errors, unexpected list envelopes, evidence
of pagination or mismatched identity. No partial batches are published.

The live artifact is a generated beli-client JSON export, not a network
capture. It includes user ID, selected rankings and bookmarks, and active
notes for those places. No photos or guides. The additional `cadence_categories`
field records selected scopes even when no rows were returned. The client
receives the account-wide notes list and filters it locally. Multi-category
behavior has only been exercised against synthetic HTTP responses.

`db import FILE --account LABEL` accepts an existing beli-export/1 JSON file.
Preserve its exact bytes. Reject mismatched identities, duplicate rankings
for a place in a category, known credential fields, and exports with warnings.
The file's declared owner must match the configured binding. This cannot
authenticate a supplied file; only use trusted exports. Files may contain
sensitive fields. Do not share archives or commit them to version control.

## Storage and replay

Under the selected account directory, raw/ contains paired .raw.json and
.manifest.json files keyed by source and SHA-256. The manifest records the
account label, source, hash and byte count. It detects accidental damage,
not malicious replacement. Keep the private archive and binding backed up.
Identical bytes from the same source reuse one snapshot. A new export time
is a distinct observation, even when restaurant lists have not changed.

Write the archive before importing into beli-cadence.sqlite. Schema v2 stores
the owner, category scopes, snapshot-specific venue facts, rankings in source
order within category, dated visits, notes and bookmarks. Each snapshot stands alone. Never infer a new
visit from a score change, or a deletion by comparing differently scoped lists.

`db import-raw --account LABEL` validates archive pairs and inserts missing
snapshots in a single transaction. Replaying into an absent database rebuilds
the index. Replaying into an existing database does not remove existing rows.
If a write was interrupted, preserve the files and check for missing pairs
before replaying. Do not discard a failed archive or overwrite a mismatched
database. A failed import does not replace earlier committed evidence.

## Offline migration

Use `db migrate --account LABEL` on v1. The migration checks the database
owner, replays verified archived bytes for every indexed snapshot, and keeps
snapshot IDs and original import timestamps. It verifies row counts before
committing the schema change. SQLite rolls back on failure. Missing or
corrupt archives must be recovered before retrying. A second migration on v2
does nothing. Queries never migrate implicitly. Use `db import-raw` separately
for any archived snapshots not yet indexed.

## Reading stats

`db stats` is local and read-only. Counts describe the latest snapshot by
UTC export time (ties by artifact key), not the union of every observation.
Source "file" reflects the supplied export's scope; "restaurants" is RES only; "categories" is a selected live batch.
The import timestamp refers to that snapshot in this database; rebuilding
can change it. Last fetch is the latest archived live observation, not the
time of offline replay or a failed attempt. Latest visit uses explicit visit
dates. Historical coverage stays unknown: a successful pull proves neither
complete lifetime history nor freshness after that observation.
