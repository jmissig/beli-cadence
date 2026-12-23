"""Command-line interface. Keep reads local and output safe for scripts."""

import argparse
import getpass
import json
import os
import sqlite3
import sys
import warnings
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from .source import app_root, status


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="beli-cadence",
        description="Cache Beli data locally. Only auth login and --live commands go online.",
    )
    cli.add_argument("--version", action="version", version="%(prog)s " + version("beli-cadence"))
    commands = cli.add_subparsers(dest="command", required=True)
    source = commands.add_parser("source", help="Check local paths or inspect an export.")
    actions = source.add_subparsers(dest="action", required=True)
    check = actions.add_parser("status", help="Show local account and cache presence.")
    check.add_argument("--account", help="Limit output to this account label.")
    check.add_argument("--config", type=Path, help="Use a different config.json.")
    inspect = actions.add_parser(
        "inspect", help="Summarize a beli-client JSON file without import."
    )
    inspect.add_argument("file", type=Path, help="Path to a beli-export/1 JSON file.")
    from .query import add_queries
    from .recs import add_commands

    add_commands(commands)
    add_queries(commands)
    auth = commands.add_parser("auth", help="Manage per-account Beli sessions.")
    verbs = auth.add_subparsers(dest="action", required=True)
    login = verbs.add_parser("login", help="Sign in online and verify the account.")
    login.add_argument("--email", help="Beli login email.")
    login.add_argument("--password-stdin", action="store_true", help="Read one line from a pipe.")
    login.add_argument("--non-interactive", "--no-input", action="store_true", help="Never prompt.")
    state = verbs.add_parser("status", help="Check local session expiry without going online.")
    clear = verbs.add_parser("clear", help="Remove the local session, keeping data and binding.")
    clear.add_argument("--force", action="store_true", help="Confirm local session removal.")
    for action in (login, state, clear):
        action.add_argument("--account", help="Local account label.")
    ingest = commands.add_parser(
        "ingest", help="Preview a category snapshot; --live contacts Beli."
    )
    ingest.set_defaults(action="ingest")
    ingest.add_argument(
        "--live", action="store_true", help="Fetch, archive and import one snapshot."
    )
    ingest.add_argument("--account", required=True, help="Bound local account label.")
    selection = ingest.add_mutually_exclusive_group()
    selection.add_argument(
        "--category",
        action="append",
        type=str.upper,
        help="Limit the pull to RES, COF, BAR, BAK or DES. Repeat for multiple categories.",
    )
    selection.add_argument(
        "--all-categories",
        action="store_true",
        help="Use all enabled categories (default). Discovery requires --live.",
    )
    db = commands.add_parser("db", help="Import or inspect local snapshots offline.")
    operations = db.add_subparsers(dest="action", required=True)
    load = operations.add_parser("import", help="Archive and import one beli-client JSON export.")
    load.add_argument("file", type=Path)
    replay = operations.add_parser("import-raw", help="Verify and replay the local archive.")
    stats = operations.add_parser("stats", help="Summarize the newest observed snapshot.")
    migrate = operations.add_parser(
        "migrate", help="Reindex schema v1 from verified local archives."
    )
    for action in (load, replay, stats, migrate):
        action.add_argument(
            "--account", required=action is not stats, help="Bound local account label."
        )
    for action in (check, inspect, login, state, clear, ingest, load, replay, stats, migrate):
        action.add_argument("--format", choices=("auto", "text", "json"), default="auto")
    return cli


def render_status(data: dict) -> None:
    print(f"App root: {data['app_root']}")
    print(f"Config: {data['config']}")
    if not data["accounts"]:
        print("No accounts configured.")
    for item in data["accounts"]:
        state = "configured" if item["configured"] else "not configured"
        raw = "present" if item["raw_present"] else "absent"
        db = "present" if item["database_present"] else "absent"
        print(f"{item['account']}: {state} · raw {raw} · database {db}")


def render_export(data: dict) -> None:
    def count(key: str) -> str:
        n = data[key]
        return f"{n} {key.removesuffix('s') if n == 1 else key}"

    print(f"{data['schema']} · exported {data['exported_at']}")
    print(" · ".join(count(k) for k in ("rankings", "bookmarks", "notes", "photos")))
    if warnings := data["warning_count"]:
        print(f"Possibly incomplete: {warnings} upstream warning{'s' if warnings != 1 else ''}.")


def auth_command(args: argparse.Namespace) -> dict:
    from . import auth

    root = app_root(os.environ)
    if args.action == "status":
        return auth.status(root, args.account)
    if args.action == "clear":
        return auth.clear(root, args.account, args.force)

    interactive = (
        not args.password_stdin
        and not args.non_interactive
        and args.format != "json"
        and sys.stdin.isatty()
        and sys.stderr.isatty()
    )
    account = args.account
    if interactive and account is None:
        account = input("Local account label: ").strip()
    label, _ = auth.select(root, account)
    email = (args.email or "").strip()
    if not email and interactive:
        email = input("Beli email: ").strip()
    if not email:
        raise ValueError("Supply --email and pipe the password using --password-stdin.")
    if args.password_stdin:
        if sys.stdin.isatty():
            raise ValueError("Use a pipe for --password-stdin, not a terminal.")
        password = sys.stdin.readline().rstrip("\r\n")
    elif interactive:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Beli password: ")
    else:
        raise ValueError("Pipe the password with --password-stdin or use an interactive terminal.")
    return auth.login(root, label, email, password)


def render_auth(data: dict) -> None:
    states = {
        "signed_in": "signed in; local session saved",
        "cleared": "local session cleared",
        "unexpired": "local access token unexpired",
        "refreshable": "access expired; local refresh token unexpired",
        "expired": "local session expired",
        "missing": "no local session",
        "unsafe": "unsafe session path or permissions",
        "invalid": "invalid session file",
        "mismatch": "session does not match account binding",
    }
    print(f"{data['account']}: {states[data['state']]}")


def render_cache(data: dict) -> None:
    if data.get("status") == "preview":
        scope = data["scope"]
        codes = ", ".join(scope) if isinstance(scope, list) else scope
        print(f"{data['account']}: {codes} preview · session {data['session']}")
        print(f"No changes. --live allows up to {data['max_reads']} reads and 1 session refresh.")
        return
    if "migrated" in data:
        print("Migrated to schema v2." if data["migrated"] else "Already at schema v2.")
    if "added" in data:
        print(f"New snapshots: {data['added']}")
    if data.get("categories"):
        print("Latest categories: " + ", ".join(data["categories"]))
    count = data["snapshots"]
    print(
        f"{data['account']}: {count} snapshot{'s' if count != 1 else ''} · latest {data['source']} "
        f"at {data['exported_at']}"
    )
    print(
        f"Rankings: {data['rankings']} · Want to Try: {data['bookmarks']} · "
        f"Visits: {data['visits']} · Notes: {data['notes']}"
    )
    print(f"Latest visit: {data['latest_visit'] or 'unknown'} · Historical coverage: unknown")


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "recs" or args.action in ("recommendations", "joint"):
            from . import recs

            data = recs.run(app_root(os.environ), args)
            render = recs.render
        elif args.command == "query":
            from .query import query, render_query

            data = query(app_root(os.environ), args)
            render = render_query
        elif args.command in {"ingest", "db"}:
            from .cache import store

            data = store(
                app_root(os.environ),
                args.account,
                args.action,
                getattr(args, "file", None),
                getattr(args, "live", False),
                getattr(args, "category", None),
                getattr(args, "all_categories", False),
            )
            render = render_cache
        elif args.command == "auth":
            data = auth_command(args)
            render = render_auth
        elif args.action == "status":
            root = app_root(os.environ)
            if args.config is not None and not args.config.is_file():
                raise ValueError("Expected an existing file for --config.")
            data = status(root, args.config or root / "config.json", args.account)
            render = render_status
        else:
            from .upstream import inspect_export

            data = inspect_export(args.file)
            render = render_export
    except (EOFError, getpass.GetPassWarning, KeyboardInterrupt):
        print("error: Input cancelled or secure prompt unavailable.", file=sys.stderr)
        return 1
    except (sqlite3.Error, OverflowError):
        print("error: Cannot read or update the local evidence database.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"error: {message}", file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(data))
    else:
        render(data)
    return 0
