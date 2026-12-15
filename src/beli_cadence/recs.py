"""Local recommendation pages and score batches, isolated from account history."""

import json
import sqlite3
from contextlib import closing

from . import auth, cache, rec_store, recs_api, upstream
from .rec_scope import area_options, search_scope


def add_commands(commands):
    cmd = commands.add_parser("recs", help="Preview or fetch a recommendation page or batch.")
    verbs = cmd.add_subparsers(dest="action", required=True)
    area = verbs.add_parser("fetch", help="Search a city or exact radius.")
    area_options(area)
    joint = verbs.add_parser("joint", help="Preview or fetch for two consenting accounts.")
    joint_options(joint)
    joint.add_argument("--live", action="store_true", help="Fetch both pages and score the union.")
    batch = verbs.add_parser("score", help="Look up predictions for specific Beli business IDs.")
    batch.add_argument("--venue-id", action="append", type=int, required=True)
    for sub in (area, batch):
        sub.add_argument("--account", required=True)
        sub.add_argument("--category", type=str.upper, default="RES")
        sub.add_argument("--format", choices=("auto", "text", "json"), default="auto")
        sub.add_argument("--live", action="store_true", help="Contact Beli and save the result.")


def joint_options(sub, offline=False):
    sub.add_argument("--account", action="append", required=True, help="Repeat for two accounts.")
    sub.add_argument(
        "--confirm-consent",
        action="store_true",
        help="Confirm both owners authorize this joint lookup.",
    )
    sub.add_argument("--category", type=str.upper, default="RES")
    sub.add_argument("--format", choices=("auto", "text", "json"), default="auto")
    area_options(sub, offline=offline)
    if offline:
        sub.add_argument("--max-age-hours", type=float, default=24)


def add_query(verbs):
    joint_options(verbs.add_parser("joint", help="Read a paired lookup offline."), offline=True)
    q = verbs.add_parser("recommendations", help="Read the latest matching cached page or batch.")
    q.add_argument("--account")
    q.add_argument("--category", type=str.upper, default="RES")
    area_options(q, offline=True)
    q.add_argument("--max-age-hours", type=float, default=24)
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
    return search_scope(args)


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


def ensure_ready(root, account):
    label, owner, directory = account
    if cache.account(root, label) != account or auth.status(root, label)["state"] not in {
        "unexpired",
        "refreshable",
    }:
        raise ValueError(f"No usable session for {label}. Run auth login first.")
    if (directory / "recommendations").is_symlink():
        raise ValueError("Refusing linked recommendation directory.")


def lookup(root, account, scope):
    ensure_ready(root, account)
    label, owner, _ = account
    path = auth.session_path(root, label)
    session = json.loads(path.read_bytes())
    data, updated = recs_api.fetch(owner, session, scope)
    if updated != session:
        auth.write_private(path, updated)
    return data


def run(root, args):
    upstream.categories_for([args.category], False)
    if args.action == "joint":
        from .joint import run_joint

        return run_joint(root, args)
    account = cache.account(root, args.account)
    label, owner, directory = account
    folder = directory / "recommendations"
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
            data = lookup(root, account, scope)
            doc = rec_store.save(folder, owner, scope, data)
    else:
        if args.limit < 1 or (args.min_score is not None and not 0 <= args.min_score <= 10):
            raise ValueError("Use a positive limit and a minimum score from 0 to 10.")
        doc = rec_store.latest(folder, owner, args, search_scope(args))
        if args.min_score is not None:
            doc["rows"] = [
                r
                for r in doc["rows"]
                if r["rec_score"] is not None and r["rec_score"] >= args.min_score
            ]
        doc["matched"] = len(doc["rows"])
        doc["rows"] = doc["rows"][: args.limit]
    rec_store.freshness(doc, getattr(args, "max_age_hours", 24))
    annotate(directory, owner, doc)
    rec_store.fill_names(folder, owner, doc)
    return {"account": label, "returned": len(doc["rows"]), **doc}


def area_label(scope):
    if "near_lat" in scope:
        return f"{scope['radius_meters']:g} m around {scope['near_lat']}, {scope['near_lng']}"
    return scope.get("locality", "score batch")


def render(data):
    scope = data["scope"]
    if "accounts" in data:
        from .joint import render_joint

        return render_joint(data)
    area = area_label(scope)
    print(f"{data['account']} · {scope['category']} · {area}")
    if data.get("preview"):
        print(
            f"Preview only · session {data['session']}. --live checks identity and does one lookup."
        )
        return
    flag = {True: "personalized", False: "not personalized", None: "personalization unknown"}
    print(f"{data['fetched_at']} · {flag[data['personalized']]} · {data['returned']} returned")
    print(f"Age: {data['age_seconds']} s" + (" · STALE" if data["stale"] else ""))
    if "box_returned" in data:
        print(f"Outside: {data['outside_radius']} · no coordinates: {data['missing_coordinates']}")
    for row in data["rows"]:
        score = row["rec_score"]
        value = "—" if score is None else f"{score:.1f}"
        label = row.get("name", "Venue")
        tags = []
        if "distance_meters" in row:
            tags.append(f"{row['distance_meters']:g} m")
        if row.get("in_rankings"):
            tags.append("ranked")
        if row.get("on_want_to_try"):
            tags.append("Want to Try")
        print(" · ".join([value, label, f"id {row['venue_id']}", *tags]))
    if data["missing_ids"]:
        print("No result for: " + ", ".join(map(str, data["missing_ids"])))
    if data["has_more"]:
        print("More results available; only the first page was fetched.")
