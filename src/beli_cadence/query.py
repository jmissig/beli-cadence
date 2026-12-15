"""One local selection path for all four evidence views."""

import json
import math
import sqlite3
from contextlib import closing

VIEWS = {
    "venues": "Ranked or bookmarked venues, once per category.",
    "rankings": "Personal rankings in source order, within each category.",
    "bookmarks": "Places on Want to Try, most recently saved first.",
    "visits": "Explicit visit dates, most recent first.",
}


def add_queries(commands):
    parser = commands.add_parser("query", help="Read the local cache, never the network.")
    verbs = parser.add_subparsers(dest="action", required=True)
    from .recs import add_query

    add_query(verbs)
    for verb, help_text in VIEWS.items():
        sub = verbs.add_parser(verb, help=help_text, description=help_text)
        sub.add_argument("--account")
        sub.add_argument("--category", action="append", type=str.upper, help="Repeat for OR.")
        sub.add_argument("--venue-id", type=int)
        sub.add_argument("--locality", help="Exact city, ignoring case.")
        sub.add_argument("--country", help="Exact country, ignoring case.")
        sub.add_argument("--cuisine", help="One exact cuisine, ignoring case.")
        sub.add_argument("--price", type=int, choices=range(1, 5))
        sub.add_argument("--min-score", type=float, help="Minimum personal score (0–10).")
        sub.add_argument("--max-score", type=float, help="Maximum personal score (0–10).")
        sub.add_argument("--near-lat", type=float)
        sub.add_argument("--near-lng", type=float)
        sub.add_argument("--radius-meters", type=float)
        sub.add_argument("--limit", type=int, default=20)
        sub.add_argument("--format", choices=("auto", "text", "json"), default="auto")


def validate(args):
    if args.limit < 1:
        raise ValueError("--limit must be positive.")
    lo = args.min_score if args.min_score is not None else 0
    hi = args.max_score if args.max_score is not None else 10
    if not 0 <= lo <= hi <= 10:
        raise ValueError("Expected 0 <= min-score <= max-score <= 10.")
    lat, lng, radius = args.near_lat, args.near_lng, args.radius_meters
    if any(x is not None for x in (lat, lng, radius)):
        if None in (lat, lng, radius) or not (
            -90 <= lat <= 90 and -180 <= lng <= 180 and 0 < radius < math.inf
        ):
            raise ValueError("Supply valid --near-lat, --near-lng and positive --radius-meters.")


def distance(lat1, lng1, lat2, lng2):
    a, b = math.radians(lat1), math.radians(lat2)
    h = (
        math.sin((a - b) / 2) ** 2
        + math.cos(a) * math.cos(b) * math.sin(math.radians(lng1 - lng2) / 2) ** 2
    )
    return 12742000 * math.asin(math.sqrt(min(1, h)))


def matches(row, args):
    if args.category and row["category"] not in args.category:
        return False
    for field in ("venue_id", "price"):
        if getattr(args, field) is not None and getattr(args, field) != row[field]:
            return False
    for field in ("locality", "country"):
        value = getattr(args, field)
        if value is not None and (row[field] or "").casefold() != value.casefold():
            return False
    if args.cuisine and args.cuisine.casefold() not in {c.casefold() for c in row["cuisines"]}:
        return False
    score = row["personal_score"]
    if args.min_score is not None and (score is None or score < args.min_score):
        return False
    if args.max_score is not None and (score is None or score > args.max_score):
        return False
    if args.radius_meters is not None:
        if row["lat"] is None or row["lng"] is None:
            return False
        meters = distance(args.near_lat, args.near_lng, row["lat"], row["lng"])
        if meters > args.radius_meters:
            return False
        row["distance_meters"] = round(meters, 1)
    return True


# Restrict each branch before UNION so historical observations never become current.
BASE = """
WITH candidates AS (
    SELECT snapshot, category, place FROM current_scopes JOIN rankings USING(snapshot,category)
    UNION
    SELECT snapshot, category, place FROM current_scopes JOIN bookmarks USING(snapshot,category)
)
SELECT c.category, c.place AS venue_id, v.name, v.city AS locality, v.country, v.neighborhood,
       v.cuisines, v.price, v.lat, v.lng, v.google_place_id, v.beli_link, s.exported_at,
       r.position AS rank, r.score AS personal_score, r.ranked_at, r.latest_visit,
       b.place IS NOT NULL AS bookmarked, b.added_at
       {extra}
FROM candidates c
JOIN current_scopes s USING(snapshot,category)
JOIN venues v USING(snapshot,place)
LEFT JOIN rankings r USING(snapshot,category,place)
LEFT JOIN bookmarks b USING(snapshot,category,place)
{selection}
"""
SELECTION = {
    "venues": "ORDER BY v.name COLLATE NOCASE,c.category,c.place",
    "rankings": "WHERE r.place IS NOT NULL ORDER BY c.category,r.position,c.place",
    "bookmarks": "WHERE b.place IS NOT NULL ORDER BY julianday(b.added_at) DESC,c.category,c.place",
    "visits": """JOIN visits d USING(snapshot,category,place)
                ORDER BY d.visit_date DESC,c.category,c.place""",
}


def query(root, args):
    from .cache import account, check_owner

    validate(args)
    name, owner, directory = account(root, args.account)
    path = directory / "beli-cadence.sqlite"
    if not path.is_file():
        raise ValueError("No local database. Import a snapshot first.")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        check_owner(db, owner)
        if db.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise ValueError("Expected schema v2. For v1 run db migrate --account LABEL.")
        db.row_factory = sqlite3.Row
        scopes = [
            dict(s)
            for s in db.execute(
                "SELECT category,source,exported_at FROM current_scopes ORDER BY category"
            )
            if not args.category or s["category"] in args.category
        ]
        missing = sorted(set(args.category or []) - {s["category"] for s in scopes})
        rows = []
        total = 0
        sql = BASE.format(
            extra=",d.visit_date" if args.action == "visits" else "",
            selection=SELECTION[args.action],
        )
        for record in db.execute(sql):
            row = dict(record)
            row["cuisines"] = json.loads(row["cuisines"])
            row["bookmarked"] = bool(row["bookmarked"])
            if matches(row, args):
                total += 1
                if len(rows) < args.limit:
                    rows.append(row)
    filters = {
        k: v
        for k, v in vars(args).items()
        if v is not None and k not in ("action", "account", "command", "format", "limit")
    }
    return {
        "account": name,
        "query": args.action,
        "filters": filters,
        "scopes": scopes,
        "uncached_categories": missing,
        "coverage": "unknown",
        "limit": args.limit,
        "total": total,
        "returned": len(rows),
        "rows": rows,
    }


def render_query(data):
    print(f"{data['account']} · {data['query']}: {data['returned']} of {data['total']}")
    for s in data["scopes"]:
        print(f"  {s['category']} as of {s['exported_at']} ({s['source']})")
    if data["uncached_categories"]:
        print("Not cached: " + ", ".join(data["uncached_categories"]))
    for row in data["rows"]:
        fields = [row["category"], row["name"], row["locality"]]
        if "visit_date" in row:
            fields.insert(0, row["visit_date"])
        if row["rank"] is not None:
            fields.append(f"#{row['rank']}")
        if row["personal_score"] is not None:
            fields.append(f"score {row['personal_score']:g}")
        if row["bookmarked"]:
            fields.append("Want to Try")
        if "distance_meters" in row:
            fields.append(f"{row['distance_meters']:g} m")
        fields.append(f"id {row['venue_id']}")
        print(" · ".join(f for f in fields if f))
