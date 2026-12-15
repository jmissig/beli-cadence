# Recommendation lookups

These operations are separate from history ingestion. Only an explicit
`--live` with a bound `--account` performs an identity check, a token refresh
if needed, and one lookup per operation (joint budgets below). Neither operation modifies Beli lists. No retries,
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

## Geographic scope

Instead of `--locality`, supply `--near-lat`, `--near-lng`, and positive
`--radius-meters` together. Beli receives the center and a bounding box.
The CLI measures great-circle distance and keeps only candidates within the
circle, preserving page order. Missing coordinates and out-of-radius places
are counted separately. Total matching and pagination apply to the box,
not the circle. No extra page is fetched to fill the limit. Searches that
cross a pole or the date line are rejected rather than silently truncated.

## Offline selection

`query recommendations` without area filters selects the latest individual
page in the category. With a city or radius, match the full search scope:
category, city or exact coordinates and radius, cuisine, price ceiling,
not-been flag and original page size. City and cuisine ignore case. Default
page size is 15. Use `--page-size` to match a different fetch `--limit`;
query `--limit` and `--min-score` filter that page locally after selection.

Use `--batch` for the newest individual batch, or `--venue-id` for the newest
matching observation of one venue. Names missing from scores can come from
the same account's history, then its individual discovery pages in the same
category. Never borrow another account's scores or names. History flags reflect
the timestamp of the category snapshot, not proof that a visit never occurred.

A cache miss is an error, an empty cached result is not. Age is in seconds.
At 24 hours (override with positive `--max-age-hours`) results are marked stale,
not discarded. Neither stale results nor misses cause a network request.

## Joint lookups

`recs joint` takes two explicit, distinct `--account` labels and one shared
search scope. A preview needs no live connection. Both owners must authorize
sharing candidates and scores: `--confirm-consent` is the operator's assertion
of consent, not a way to obtain it. Require it for live searches and offline
`query joint`. Never infer a second account or use a joint cache for solo reads.

Before any requests, check both sessions. Fetch one page per account, union
the candidates by Beli business ID, then score the same IDs for each account.
Only candidate IDs go to both scoring calls, never the other person's ratings.
At most 50 results per page, 100 unique candidates, two discovery and two
scoring calls, each with an identity check and at most one refresh. Skip both
batches if the union is empty. Stop on failure; never retry or return a partial pair.

Order is first discovery followed by unseen candidates from the second page,
not a joint ranking. `--not-been` applies separately to each discovery, not to
the union. JSON distinguishes each person's discovery score, batch score, a
missing batch row, and each response's personalization flag. A zero is a score.

The two private observations share a random run ID. Each contains only its own
page and batch, not the other person's scores. Offline replay requires both
halves of the same run and the exact original search scope. Never combine
independently refreshed pages or allow a half-written pair to satisfy a query.
