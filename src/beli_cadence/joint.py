"""Two explicitly authorized accounts, each retaining only its own observations."""

from uuid import uuid4

from . import auth, cache, rec_store
from .rec_scope import canonical, search_scope
from .recs import area_label, ensure_ready, lookup


def paired(accounts, scope):
    def observations(account):
        _, owner, directory = account
        for doc in rec_store.read(
            directory / "recommendations", owner, scope["category"], joint=True
        ):
            if canonical(doc["scope"]) == canonical(scope):
                yield doc

    other = {d["joint_run"]: d for d in observations(accounts[1])}
    for first in observations(accounts[0]):
        second = other.get(first["joint_run"])
        if second:
            return first, second
    raise ValueError("No complete cached joint lookup for these accounts and scope.")


def collect(root, accounts, scope):
    # Both sessions must be available before either discovery starts.
    for account in accounts:
        ensure_ready(root, account)
    pages = [lookup(root, a, scope) for a in accounts]
    ids = list(dict.fromkeys(r["venue_id"] for p in pages for r in p["rows"]))
    if len(ids) > 100:
        raise ValueError("Too many joint candidates.")
    batch = {"kind": "score", "category": scope["category"], "venue_ids": ids}
    scores = [lookup(root, a, batch) if ids else None for a in accounts]
    # No account pairs, aggregate rankings or other person's scores in either file.
    # A half-written pair can't be read as a completed run.
    run_id = uuid4().hex
    return [
        rec_store.save(a[2] / "recommendations", a[1], scope, {**page, "batch": score}, run_id)
        for a, page, score in zip(accounts, pages, scores, strict=True)
    ]


def combine(labels, docs, hours):
    venues = {}
    by_account = {}
    info = {}
    for label, doc in zip(labels, docs, strict=True):
        rec_store.freshness(doc, hours)
        page = {r["venue_id"]: r for r in doc["rows"]}
        for key, row in page.items():
            venues.setdefault(key, row)
        batch = doc["batch"]
        scores = {r["venue_id"]: r for r in batch["rows"]} if batch else {}
        by_account[label] = (page, scores)
        info[label] = {
            k: doc[k]
            for k in (
                "personalized",
                "fetched_at",
                "age_seconds",
                "stale",
                "total_matching",
                "has_more",
            )
        }
        info[label]["batch_personalized"] = batch["personalized"] if batch else None
        info[label]["discovery_ids"] = list(page)
        for key in ("box_returned", "missing_coordinates", "outside_radius"):
            if key in doc:
                info[label][key] = doc[key]
    rows = []
    for key, venue in venues.items():
        values = {}
        for label, (page, scores) in by_account.items():
            values[label] = {
                "discovered": key in page,
                "discovery_score": page.get(key, {}).get("rec_score"),
                "batch_missing": key not in scores,
                "rec_score": scores.get(key, {}).get("rec_score"),
            }
        row = {k: venue.get(k) for k in ("venue_id", "name", "city", "distance_meters")}
        rows.append({**row, "scores": values})
    return {
        "accounts": labels,
        "scope": docs[0]["scope"],
        "observations": info,
        "max_age_hours": hours,
        "returned": len(rows),
        "rows": rows,
    }


def run_joint(root, args):
    labels = args.account
    if len(labels) != 2 or len(set(labels)) != 2:
        raise ValueError("Specify two different --account labels.")
    scope = search_scope(args)
    if scope is None:
        raise ValueError("Specify a city or radius for this joint lookup.")
    preview = args.command == "recs" and not args.live
    if not preview and not args.confirm_consent:
        raise ValueError("Both owners must authorize this lookup. Use --confirm-consent.")
    accounts = [cache.account(root, name) for name in labels]
    if accounts[0][1] == accounts[1][1]:
        raise ValueError("Choose two distinct Beli users.")
    if preview:
        return {
            "accounts": labels,
            "scope": scope,
            "preview": True,
            "max_candidates": 2 * scope["limit"],
            "max_discoveries": 2,
            "max_batches": 2,
            "max_identity_checks": 4,
            "max_refreshes": 4,
        }
    if args.command == "query":
        docs = paired(accounts, scope)
    else:
        with auth.locked(root):
            docs = collect(root, accounts, scope)
    return combine(labels, docs, getattr(args, "max_age_hours", 24))


def render_joint(data):
    print(" + ".join(data["accounts"]) + " · " + area_label(data["scope"]))
    if data.get("preview"):
        print(
            f"Preview only · up to {data['max_candidates']} candidates. "
            "At most 2 pages, 2 batches, 4 identity checks and 4 session refreshes."
        )
        return
    flags = {True: "personalized", False: "not personalized", None: "unknown"}
    for label, info in data["observations"].items():
        print(
            f"{label}: page {flags[info['personalized']]} · "
            f"batch {flags[info['batch_personalized']]} · {info['age_seconds']} s old"
            + (" · STALE" if info["stale"] else "")
        )
    print(f"{data['returned']} candidates")
    for row in data["rows"]:
        fields = []
        for name, item in row["scores"].items():
            score = item["rec_score"]
            text = "missing" if item["batch_missing"] else "—" if score is None else f"{score:.1f}"
            fields.append(f"{name}: {text}")
        if row["distance_meters"] is not None:
            fields.append(f"{row['distance_meters']:g} m")
        print(" · ".join([row["name"], *fields, f"id {row['venue_id']}"]))
