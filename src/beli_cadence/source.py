"""Read-only local source discovery. Never load credentials or create files."""

import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path


def app_root(env: Mapping[str, str]) -> Path:
    if override := env.get("BELI_CADENCE_APP_SUPPORT_DIR"):
        return Path(override).expanduser()
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = Path(env.get("XDG_DATA_HOME", ""))
        base = xdg if xdg.is_absolute() else Path.home() / ".local" / "share"
    return base / "beli-cadence"


def check_label(label: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", label):
        raise ValueError("Invalid account label: use letters, digits, hyphens or underscores.")


def read_config(config: Path, account: str | None = None) -> dict:
    if account is not None:
        check_label(account)
    try:
        doc = json.loads(config.read_text(encoding="utf-8"))
    except FileNotFoundError:
        doc = {}
    except ValueError:
        raise ValueError("Cannot parse config.json; check the JSON syntax.") from None
    accounts = doc.get("accounts", {}) if isinstance(doc, dict) else None
    if not isinstance(accounts, dict) or not all(isinstance(v, dict) for v in accounts.values()):
        raise ValueError("Expected a config object with accounts keyed by label.")
    for label in accounts:
        check_label(label)
    labels = {label.lower(): label for label in accounts}
    if len(labels) != len(accounts):
        raise ValueError("Account labels collide when ignoring case.")
    if account and labels.get(account.lower(), account) != account:
        raise ValueError("Account label case does not match the configured account.")

    doc.setdefault("accounts", {})
    return doc


def status(root: Path, config: Path, account: str | None) -> dict:
    accounts = read_config(config, account)["accounts"]
    rows = []
    for label in [account] if account else sorted(accounts):
        directory = root / "accounts" / label
        rows.append(
            {
                "account": label,
                "configured": label in accounts,
                "raw_present": (directory / "raw").is_dir(),
                "database_present": (directory / "beli-cadence.sqlite").is_file(),
            }
        )
    return {"app_root": str(root), "config": str(config), "accounts": rows}
