"""Local recommendation pages and score batches, isolated from account history."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

from . import auth, cache, recs_api, upstream


def add_commands(commands):
    cmd = commands.add_parser("recs", help="Preview or fetch a recommendation page or batch.")
    verbs = cmd.add_subparsers(dest="action", required=True)
    area = verbs.add_parser("fetch", help="One ranked page by exact Beli city.")
    area.add_argument("--locality", required=True, help="Beli city, e.g. San Mateo, CA")
    area.add_argument("--limit", type=int, default=15)
    area.add_argument("--max-price", type=int, choices=(1, 2, 3, 4))
    area.add_argument("--cuisine")
    area.add_argument("--not-been", action="store_true", help="Exclude visits known to Beli.")
    batch = verbs.add_parser("score", help="Look up predictions for specific Beli business IDs.")
    batch.add_argument("--venue-id", action="append", type=int, required=True)
    for sub in (area, batch):
        sub.add_argument("--account", required=True)
        sub.add_argument("--category", type=str.upper, default="RES")
        sub.add_argument("--format", choices=("auto", "text", "json"), default="auto")
        sub.add_argument("--live", action="store_true", help="Contact Beli and save the result.")


def add_query(verbs):
    q = verbs.add_parser("recommendations", help="Read the latest matching cached page or batch.")
    q.add_argument("--account")
    q.add_argument("--category", type=str.upper, default="RES")
    q.add_argument("--locality", help="Select latest city page, ignoring case.")
    q.add_argument("--venue-id", type=int, help="Select latest observation for one venue.")
    q.add_argument("--batch", action="store_true", help="Select score batches only.")
    q.add_argument("--min-score", type=float)
    q.add_argument("--limit", type=int, default=20)
    q.add_argument("--format", choices=("auto", "text", "json"), default="auto")


def scope_for(args):
    scope = {"kind": args.action, "category": args.category}
    if args.action == "score":
        ids = list(dict.fromkeys(args.venue_id))
        if len(ids) > 100 or not all(0 < i < 2**63 for i in ids):
            raise ValueError("Supply 1–100 distinct positive venue IDs.")
        return {**scope, "venue_ids": ids}
    if not 1 <= args.limit <= 50 or not args.locality.strip():
        raise ValueError("Supply a city and a page size from 1 to 50.")
    return {
        **scope,
        "locality": args.locality.strip(),
        "limit": args.limit,
        "max_price": args.max_price,
        "cuisine": args.cuisine,
        "not_been": args.not_been,
    }


def latest(folder, owner, args):
    if args.batch and args.locality:
        raise ValueError("A score batch has no locality.")
    for path in sorted(folder.glob("*.json"), reverse=True):
        if path.is_symlink():
            raise ValueError("Refusing linked recommendation data.")
        doc = json.loads(path.read_bytes())
        if doc["owner"] != owner:
            raise ValueError("Recommendation cache belongs to another account.")
        scope = doc["scope"]
        if scope["category"] != args.category:
            continue
        if args.batch and scope["kind"] != "score":
            continue
        if (
            args.locality
            and scope.get("locality", "").casefold() != args.locality.strip().casefold()
        ):
            continue
        if args.venue_id is not None:
            doc["rows"] = [r for r in doc["rows"] if r["venue_id"] == args.venue_id]
            if not doc["rows"] and args.venue_id not in doc["missing_ids"]:
                continue
        elif not args.batch and scope["kind"] != "fetch":
            continue
        return doc
    raise ValueError("No matching cached recommendations. No network request made.")


def annotate(directory, owner, doc):
    """Optional local context; a missing observation does not prove a non-visit."""
    path = directory / "beli-cadence.sqlite"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        cache.check_owner(db, owner)
        if db.execute("PRAGMA user_version").fetchone()[0] != 2:
            return
        scope = db.execute(
            "SELECT snapshot,exported_at FROM current_scopes WHERE category=?",
            (doc["scope"]["category"],),
        ).fetchone()
        if not scope:
            return
        doc["history_as_of"] = scope[1]
        for row in doc["rows"]:
            info = db.execute(
                """SELECT v.name,r.position,b.place IS NOT NULL
                FROM venues v LEFT JOIN rankings r
                ON r.snapshot=v.snapshot AND r.place=v.place AND r.category=?
                LEFT JOIN bookmarks b ON b.snapshot=v.snapshot AND b.place=v.place AND b.category=?
                WHERE v.snapshot=? AND v.place=?""",
                (doc["scope"]["category"], doc["scope"]["category"], scope[0], row["venue_id"]),
            ).fetchone()
            if info:
                row.setdefault("name", info[0])
            row["in_rankings"] = bool(info and info[1])
            row["on_want_to_try"] = bool(info and info[2])


def run(root, args):
    upstream.categories_for([args.category], False)
    label, owner, directory = cache.account(root, args.account)
    folder = directory / "recommendations"
    if folder.is_symlink():
        raise ValueError("Refusing linked recommendation directory.")
    if args.command == "recs":
        scope = scope_for(args)
        if not args.live:
            return {
                "account": label,
                "scope": scope,
                "preview": True,
                "session": auth.status(root, label)["state"],
            }
        with auth.locked(root):
            if cache.account(root, label)[1] != owner or auth.status(root, label)["state"] not in {
                "unexpired",
                "refreshable",
            }:
                raise ValueError("No usable session. Run auth login first.")
            path = auth.session_path(root, label)
            session = json.loads(path.read_bytes())
            data, updated = recs_api.fetch(owner, session, scope)
            if updated != session:
                auth.write_private(path, updated)
            stamp = datetime.now(UTC)
            doc = {"owner": owner, "scope": scope, "fetched_at": stamp.isoformat(), **data}
            folder.mkdir(mode=0o700, exist_ok=True)
            auth.write_private(folder / f"{stamp:%Y%m%dT%H%M%S%f}-{uuid4().hex}.json", doc)
    else:
        if args.limit < 1 or (args.min_score is not None and not 0 <= args.min_score <= 10):
            raise ValueError("Use a positive limit and a minimum score from 0 to 10.")
        try:
            doc = latest(folder, owner, args)
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
            raise ValueError("Invalid recommendation cache. No network request made.") from None
        if args.min_score is not None:
            doc["rows"] = [
                r
                for r in doc["rows"]
                if r["rec_score"] is not None and r["rec_score"] >= args.min_score
            ]
        doc["matched"] = len(doc["rows"])
        doc["rows"] = doc["rows"][: args.limit]
    del doc["owner"]
    annotate(directory, owner, doc)
    return {"account": label, "returned": len(doc["rows"]), **doc}


def render(data):
    scope = data["scope"]
    area = scope.get("locality", "score batch")
    print(f"{data['account']} · {scope['category']} · {area}")
    if data.get("preview"):
        print(
            f"Preview only · session {data['session']}. --live checks identity and does one lookup."
        )
        return
    flag = {True: "personalized", False: "not personalized", None: "personalization unknown"}
    print(f"{data['fetched_at']} · {flag[data['personalized']]} · {data['returned']} returned")
    for row in data["rows"]:
        score = row["rec_score"]
        value = "—" if score is None else f"{score:.1f}"
        label = row.get("name", "Venue")
        tags = []
        if row.get("in_rankings"):
            tags.append("ranked")
        if row.get("on_want_to_try"):
            tags.append("Want to Try")
        print(" · ".join([value, label, f"id {row['venue_id']}", *tags]))
    if data["missing_ids"]:
        print("No result for: " + ", ".join(map(str, data["missing_ids"])))
    if data["has_more"]:
        print("More results available; only the first page was fetched.")
