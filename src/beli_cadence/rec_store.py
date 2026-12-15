"""Private, account-local recommendation observations. No network access."""

import json
import math
from datetime import UTC, datetime
from uuid import uuid4

from . import auth
from .rec_scope import canonical


def save(folder, owner, scope, data, run_id=None):
    if folder.is_symlink():
        raise ValueError("Refusing linked recommendation directory.")
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(UTC)
    doc = {"scope": scope, "fetched_at": stamp.isoformat(), **data}
    name = f"{stamp:%Y%m%dT%H%M%S%f}-{uuid4().hex}.json"
    if run_id:
        doc["joint_run"] = run_id
    auth.write_private(folder / name, {"owner": owner, **doc})
    return doc


def read(folder, owner, category, *, joint=False):
    if folder.is_symlink():
        raise ValueError("Refusing linked recommendation directory.")
    for path in sorted(folder.glob("*.json"), reverse=True):
        if path.is_symlink():
            raise ValueError("Refusing linked recommendation data.")
        try:
            doc = json.loads(path.read_bytes())
            if doc.pop("owner") != owner:
                raise ValueError("Recommendation cache belongs to another account.")
            if doc["scope"]["category"] != category or ("joint_run" in doc) != joint:
                continue
            if not isinstance(doc["rows"], list):
                raise TypeError
            yield doc
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
            raise ValueError("Invalid recommendation cache. No network request made.") from None


def freshness(doc, hours):
    if not 0 < hours < math.inf:
        raise ValueError("--max-age-hours must be positive.")
    try:
        age = (datetime.now(UTC) - datetime.fromisoformat(doc["fetched_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid observation time.") from None
    doc.update(
        age_seconds=max(0, int(age)), stale=age < 0 or age >= hours * 3600, max_age_hours=hours
    )


def latest(folder, owner, args, scope):
    if args.batch and scope:
        raise ValueError("A score batch has no search area.")
    for doc in read(folder, owner, args.category):
        saved = doc["scope"]
        if args.batch and saved["kind"] != "score":
            continue
        if scope and canonical(saved) != canonical(scope):
            continue
        if args.venue_id is not None:
            doc["rows"] = [r for r in doc["rows"] if r["venue_id"] == args.venue_id]
            if not doc["rows"] and args.venue_id not in doc["missing_ids"]:
                continue
        elif not args.batch and saved["kind"] != "fetch":
            continue
        return doc
    raise ValueError("No matching cached recommendations. No network request made.")


def fill_names(folder, owner, doc):
    missing = {r["venue_id"]: r for r in doc["rows"] if not r.get("name")}
    if not missing:
        return
    for page in read(folder, owner, doc["scope"]["category"]):
        if page["scope"]["kind"] != "fetch":
            continue
        for row in page["rows"]:
            if row["venue_id"] in missing and row.get("name"):
                missing.pop(row["venue_id"]).update(name=row["name"], name_as_of=page["fetched_at"])
        if not missing:
            return
