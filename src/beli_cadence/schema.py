"""Snapshot-scoped venue metadata and the replayable SQLite index."""

import json
from collections import Counter
from datetime import UTC

SCHEMA = """
CREATE TABLE IF NOT EXISTS identity (owner TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, exported_at TEXT NOT NULL, imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scopes (
    snapshot TEXT, category TEXT, PRIMARY KEY(snapshot, category)
);
CREATE TABLE IF NOT EXISTS venues (
    snapshot TEXT, place INTEGER, name TEXT, city TEXT, neighborhood TEXT, country TEXT,
    lat REAL, lng REAL, cuisines TEXT, price INTEGER, google_place_id TEXT, beli_link TEXT,
    PRIMARY KEY(snapshot, place)
);
CREATE TABLE IF NOT EXISTS rankings (
    snapshot TEXT, category TEXT, place INTEGER, position INTEGER, score REAL,
    ranking_id INTEGER, ranked_at TEXT, latest_visit TEXT,
    PRIMARY KEY (snapshot, category, place)
);
CREATE TABLE IF NOT EXISTS visits (
    snapshot TEXT, category TEXT, place INTEGER, visit_date TEXT
);
CREATE TABLE IF NOT EXISTS notes (snapshot TEXT, place INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS bookmarks (
    snapshot TEXT, category TEXT, place INTEGER, added_at TEXT,
    PRIMARY KEY (snapshot, category, place)
);
CREATE INDEX IF NOT EXISTS by_visit ON visits(snapshot, category, place);
CREATE INDEX IF NOT EXISTS by_note ON notes(snapshot, place);
CREATE VIEW IF NOT EXISTS current_scopes AS
    SELECT snapshot, category, exported_at, source FROM (
        SELECT scopes.*, exported_at, source,
               row_number() OVER (PARTITION BY category ORDER BY exported_at DESC,id DESC) AS n
        FROM scopes JOIN snapshots ON snapshot=id
    ) WHERE n=1;
"""


def iso(value):
    return value.isoformat() if value else None


def index_snapshot(db, key, source, snapshot, imported_at):
    stamp = snapshot.exported_at.astimezone(UTC).isoformat(timespec="microseconds")
    if not db.execute(
        "INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?)", (key, source, stamp, imported_at)
    ).rowcount:
        return False

    raw = snapshot.raw
    # Early restaurant-only snapshots didn't always tag bookmarks.
    fallback = "RES" if source == "restaurants" else "UNKNOWN"
    categories = {r.category for r in raw.rankings} | {
        b.category or fallback for b in raw.bookmarks
    }
    if source == "restaurants":
        categories.add("RES")
    if snapshot.cadence_categories is not None:
        declared = set(snapshot.cadence_categories)
        if not declared or not categories <= declared:
            raise ValueError("Inconsistent snapshot category scope.")
        categories = declared
    db.executemany("INSERT INTO scopes VALUES (?,?)", ((key, c) for c in sorted(categories)))
    # Prefer ranking metadata to a sparser bookmark for the same venue.
    venues = {row.business.id: row.business for row in (*raw.bookmarks, *raw.rankings)}
    db.executemany(
        "INSERT INTO venues VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            (
                key,
                v.id,
                v.name,
                v.city,
                v.neighborhood,
                v.country,
                v.lat,
                v.lng,
                json.dumps(v.cuisines),
                v.price,
                v.place_id,
                v.quick_link,
            )
            for v in venues.values()
        ),
    )
    ranks = Counter()
    for entry in raw.rankings:
        ranks[entry.category] += 1
        place = entry.business.id
        db.execute(
            "INSERT INTO rankings VALUES (?,?,?,?,?,?,?,?)",
            (
                key,
                entry.category,
                place,
                ranks[entry.category],
                entry.score,
                entry.id,
                iso(entry.created_dt),
                iso(entry.latest_visit_date),
            ),
        )
        db.executemany(
            "INSERT INTO visits VALUES (?,?,?,?)",
            ((key, entry.category, place, d.isoformat()) for d in entry.visit_dates),
        )
    db.executemany(
        "INSERT INTO notes VALUES (?,?,?)", ((key, n.business, n.value) for n in raw.notes)
    )
    db.executemany(
        "INSERT INTO bookmarks VALUES (?,?,?,?)",
        ((key, b.category or fallback, b.business.id, iso(b.start_dt)) for b in raw.bookmarks),
    )
    return True


def migrate(db, items):
    """Reindex v1 in one transaction. Caller checks owner and commits or rolls back."""
    previous = dict(db.execute("SELECT id,imported_at FROM snapshots"))
    # executescript commits any pending transaction, so start inside the script.
    tables = ("snapshots", "rankings", "visits", "bookmarks", "notes")
    renames = "".join(f"ALTER TABLE {t} RENAME TO v1_{t};" for t in tables)
    db.executescript("BEGIN IMMEDIATE;" + renames + SCHEMA)
    for key, source, snapshot in items:
        if key in previous:
            index_snapshot(db, key, source, snapshot, previous.pop(key))
    if previous:
        raise ValueError("Missing archive for an existing snapshot; migration cancelled.")
    for table in tables:
        if (
            db.execute(f"SELECT count(*) FROM {table}").fetchone()
            != db.execute(f"SELECT count(*) FROM v1_{table}").fetchone()
        ):
            raise ValueError("Snapshot row counts changed; migration cancelled.")
    for table in tables:
        db.execute(f"DROP TABLE v1_{table}")
    db.execute("PRAGMA user_version=2")
