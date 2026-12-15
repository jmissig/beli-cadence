"""Immutable source snapshots and an offline, rebuildable account database."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import auth, upstream
from .schema import SCHEMA, index_snapshot, migrate


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def account(root: Path, label: str | None) -> tuple[str, str, Path]:
    name, doc = auth.select(root, label)
    owner = doc["accounts"].get(name, {}).get("user_id")
    if not isinstance(owner, str) or not owner.strip():
        raise ValueError("Account has no verified user ID. Run auth login first.")
    directory = root / "accounts" / name
    for path in (directory / "raw", directory / "beli-cadence.sqlite"):
        if path.is_symlink():
            raise ValueError("Refusing a linked cache path.")
    return name, owner, directory


def validate(payload: bytes, owner: str) -> upstream.Snapshot:
    snapshot = upstream.parse_export(payload)
    if snapshot.user.id != owner:
        raise ValueError("Export owner does not match the configured account.")
    if snapshot.warnings:
        raise ValueError("Partial export: upstream warnings present. Existing cache unchanged.")

    def reject_credentials(record):
        if {key.lower() for key in record} & {
            "access",
            "refresh",
            "token",
            "access_token",
            "refresh_token",
            "password",
            "authorization",
            "cookie",
        }:
            raise ValueError("Refusing to archive possible credentials.")
        return record

    json.loads(payload, object_hook=reject_credentials)
    bookmark_keys = [(b.category, b.business.id) for b in snapshot.raw.bookmarks]
    if len(bookmark_keys) != len(set(bookmark_keys)):
        raise ValueError("Duplicate bookmark in category.")
    keys = [(r.category, r.business.id) for r in snapshot.raw.rankings]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate place in a ranking category.")
    return snapshot


def preserve(directory: Path, name: str, source: str, payload: bytes) -> str:
    raw = directory / "raw"
    raw.mkdir(mode=0o700, exist_ok=True)
    digest = hashlib.sha256(payload).hexdigest()
    key = f"{source}-{digest}"
    path = raw / f"{key}.raw.json"
    manifest = raw / f"{key}.manifest.json"
    meta = {"account": name, "source": source, "sha256": digest, "bytes": len(payload)}
    if path.is_symlink() or manifest.is_symlink():
        raise ValueError("Refusing a linked archive file.")
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError("Archived content failed verification.")
    else:
        auth.write_bytes(path, payload)
    if manifest.exists():
        if json.loads(manifest.read_bytes()) != meta:
            raise ValueError("Archive manifest does not match.")
    else:
        auth.write_private(manifest, meta)
    return key


def insert(db, key, source, snapshot):
    return index_snapshot(db, key, source, snapshot, now())


def check_owner(db, owner):
    if db.execute("SELECT owner FROM identity").fetchall() != [(owner,)]:
        raise ValueError("Database does not match the selected account.")


def stats(name: str, owner: str, directory: Path) -> dict:
    path = directory / "beli-cadence.sqlite"
    if not path.is_file():
        raise ValueError("No local database. Import a snapshot first.")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        check_owner(db, owner)
        latest = db.execute(
            "SELECT id,source,exported_at,imported_at FROM snapshots "
            "ORDER BY exported_at DESC,id DESC LIMIT 1"
        ).fetchone()
        if not latest:
            raise ValueError("No imported snapshots.")
        key, source, exported, imported = latest
        counts = {
            table: db.execute(f"SELECT count(*) FROM {table} WHERE snapshot=?", (key,)).fetchone()[
                0
            ]
            for table in ("rankings", "bookmarks", "visits", "notes")
        }
        version = db.execute("PRAGMA user_version").fetchone()[0]
        return {
            "schema_version": version,
            "categories": [
                row[0]
                for row in db.execute(
                    "SELECT category FROM scopes WHERE snapshot=? ORDER BY category", (key,)
                )
            ]
            if version == 2
            else None,
            "account": name,
            "source": source,
            "coverage": "unknown",
            "snapshots": db.execute("SELECT count(*) FROM snapshots").fetchone()[0],
            "exported_at": exported,
            "imported_at": imported,
            "last_fetched_at": db.execute(
                "SELECT max(exported_at) FROM snapshots "
                "WHERE source IN ('restaurants','categories')"
            ).fetchone()[0],
            "latest_visit": db.execute(
                "SELECT max(visit_date) FROM visits WHERE snapshot=?", (key,)
            ).fetchone()[0],
            **counts,
        }


def replay(directory, name, owner):
    raw = directory / "raw"
    paths = sorted(raw.glob("*.manifest.json"))
    if {m.name.removesuffix(".manifest.json") for m in paths} != {
        p.name.removesuffix(".raw.json") for p in raw.glob("*.raw.json")
    }:
        raise ValueError("Archive contains an unmatched snapshot or manifest.")
    if not paths:
        raise ValueError("No archived snapshots to replay.")
    for manifest in paths:
        key = manifest.name.removesuffix(".manifest.json")
        path = raw / f"{key}.raw.json"
        if manifest.is_symlink() or path.is_symlink():
            raise ValueError("Refusing a linked archive file.")
        source = key.partition("-")[0]
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        expected = {"account": name, "source": source, "bytes": len(payload), "sha256": digest}
        if (
            source not in ("restaurants", "file", "categories")
            or key != f"{source}-{digest}"
            or json.loads(manifest.read_bytes()) != expected
        ):
            raise ValueError("Archive manifest or content failed verification.")
        yield key, source, validate(payload, owner)


def store(root, label, action, file=None, live=False, selected=None, discover=False):
    name, owner, directory = account(root, label)
    if action == "stats":
        return stats(name, owner, directory)
    categories = upstream.categories_for(selected, discover)
    if action == "ingest" and not live:
        return {
            "account": name,
            "status": "preview",
            "scope": categories or "all enabled",
            "max_reads": upstream.budget(categories),
            "max_refreshes": 1,
            "session": auth.status(root, name)["state"],
        }
    if action == "import-raw" and not (directory / "raw").is_dir():
        raise ValueError("No archived snapshots to replay.")
    with auth.locked(root):
        if account(root, name)[1] != owner:
            raise ValueError("Account binding changed.")
        path = directory / "beli-cadence.sqlite"
        version = None
        if path.exists() and path.stat().st_size:
            with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (1, 2):
                    raise ValueError("Unrecognized database. Refusing to write.")
                check_owner(db, owner)
        if action == "migrate":
            if version is None:
                raise ValueError("No database to migrate. Use db import-raw to rebuild.")
            if version == 1:
                with closing(sqlite3.connect(path)) as db, db:
                    check_owner(db, owner)
                    migrate(db, replay(directory, name, owner))
            return {**stats(name, owner, directory), "migrated": version == 1}
        if version == 1:
            raise ValueError("Run db migrate --account LABEL before updating this database.")
        if action == "ingest":
            if auth.status(root, name)["state"] not in {"unexpired", "refreshable"}:
                raise ValueError("No usable local session. Run auth login first.")
            path = auth.session_path(root, name)
            session = json.loads(path.read_bytes())
            payload, updated = upstream.fetch_snapshot(owner, session, categories)
            if updated != session:
                auth.write_private(path, updated)
            source = "restaurants" if categories == ["RES"] else "categories"
        elif action == "import":
            payload = file.read_bytes()
            source = "file"
        elif action != "import-raw":
            raise ValueError("Unknown cache action.")

        if action == "import-raw":
            items = replay(directory, name, owner)
        else:
            snapshot = validate(payload, owner)
            (root / "accounts").mkdir(mode=0o700, exist_ok=True)
            directory.mkdir(mode=0o700, exist_ok=True)
            key = preserve(directory, name, source, payload)
            items = [(key, source, snapshot)]

        path = directory / "beli-cadence.sqlite"
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("BEGIN IMMEDIATE; PRAGMA user_version=2;" + SCHEMA)
            if not db.execute("SELECT 1 FROM identity").fetchone():
                db.execute("INSERT INTO identity VALUES (?)", (owner,))
            check_owner(db, owner)
            added = sum(insert(db, *item) for item in items)
        return {**stats(name, owner, directory), "added": added}
