# Recommendation lookups

These operations are separate from history ingestion. Only an explicit
`--live` with a bound `--account` performs an identity check, a token refresh
if needed, and one lookup. Neither operation modifies Beli lists. No retries,
pagination, or background refresh. Use only with permission. This unofficial
API can break; review Beli's terms before use.

- `recs fetch`: one score-sorted page for an exact Beli city, including the
  region when needed. Default 15 results, maximum 50. Optional `--category`
  (default RES), `--cuisine`, `--max-price` (1–4) and `--not-been` (Beli history,
  not proof of no visit). Total matching is not the number cached.
- `recs score`: one batch of up to 100 distinct Beli business IDs, supplied
  by repeating `--venue-id`. Missing IDs and null scores are not zeros. In
  particular the batch response's percentile rank is **not** the 0–10 score.
- The adapter follows the [reference contract](https://github.com/druvv/beli-mcp/blob/2d6c68250bc054f7c3cf72661b2bc3dc95c61bb2/packages/contract/src/schemas/recs.ts).
  It uses two fixed POST searches, not a general-purpose POST interface.
  Keep the upstream history client's read-only guard intact.

Each successful lookup writes a new private JSON observation under the
account's recommendations/ directory. This holds normalized scores, scope,
source ordering, time and personalization status, not credentials. Personal
ratings and community averages are not recommendation scores. A missing
personalization flag is unknown, even if the scores match a personalized page.

`query recommendations` selects the newest matching observation in the
category (RES by default). By default this is a search page, optionally
restricted by `--locality`. Use `--batch` to read batches or `--venue-id` to
look up one venue across both sources. Check JSON scope for the original
search filters. Apply `--min-score` and `--limit` locally after selection.
A cache miss is an error, an empty cached result is not. Where a local
history snapshot exists, ranked and saved flags reflect that snapshot's
category and timestamp. A place absent from the cache is not necessarily new.
