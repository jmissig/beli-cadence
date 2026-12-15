"""Command-line interface. Keep reads local and output safe for scripts."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from .source import app_root, status


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="beli-cadence", description="Inspect local Beli data without contacting Beli."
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
    for action in (check, inspect):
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


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.action == "status":
            root = app_root(os.environ)
            if args.config is not None and not args.config.is_file():
                raise ValueError("Expected an existing file for --config.")
            data = status(root, args.config or root / "config.json", args.account)
            render = render_status
        else:
            from .upstream import inspect_export

            data = inspect_export(args.file)
            render = render_export
    except (OSError, ValueError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"error: {message}", file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(data))
    else:
        render(data)
    return 0
