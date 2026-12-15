# Local queries (schema v2)

Use a bound account with an imported SQLite cache. Reads never log in,
refresh, or migrate. A single configured account can be selected implicitly.

## Which snapshot?

Each account has its own database. Select the newest observation for each
category independently by export timestamp, breaking ties by snapshot key.
Venue metadata is keyed by snapshot and Beli business ID, so a rename does
not rewrite history. A ranked place that is also a bookmark in a single
category is counted once in that category's venue view.

A captured empty category supersedes its previous rows; a category omitted
from a pull is unchanged. Older live restaurant exports imply RES, including
for bookmarks without categories. Without explicit scope, file imports imply
only categories actually present. Untagged file bookmarks use UNKNOWN.
Never infer that a missing or partial list proves a deletion.

## Views and filters

- `venues`: one row per matching category and venue, ordered by name.
- `rankings`: source position within each category. A score is the account's
  personal rating, not a prediction or community average. Rank is preserved
  after filtering.
- `bookmarks`: newest save first. A saved place need not be rated or visited.
- `visits`: newest explicit visit date first. A ranking timestamp or a
  latest-visit hint alone does not create a visit.

All filters intersect. Repeated `--category` values are alternatives.
`--venue-id` is the Beli business ID. Locality (city), country and cuisine
are case-insensitive exact matches. Price is a level from 1 through 4.
Minimum and maximum scores are inclusive, 0 through 10; unrated venues
do not pass a score filter. Radius is great-circle distance in meters;
supply both coordinates and a positive radius. Missing coordinates never
match a radius filter. Combining locality and radius requires both.

JSON reports effective filters, scoped observations, uncached requested
categories, total matches before the limit, and returned rows (default 20).
Counts are view-specific. Historical completeness is unknown. Venue links,
coordinates, Google Place IDs, and other metadata may be absent.
