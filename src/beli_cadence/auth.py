"""Account selection and local session storage. Only login contacts Beli."""

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import upstream
from .source import read_config


def select(root: Path, account: str | None) -> tuple[str, dict]:
    config = root / "config.json"
    if config.is_symlink():
        raise ValueError("Refusing a linked auth config.")
    doc = read_config(config, account)
    accounts = doc["accounts"]
    if account is None:
        if len(accounts) != 1:
            raise ValueError("Specify --account when there is not exactly one configured account.")
        account = next(iter(accounts))
    for directory in (root / "accounts", root / "accounts" / account):
        if directory.is_symlink():
            raise ValueError("Refusing a linked accounts directory.")
    return account, doc


def session_path(root: Path, account: str) -> Path:
    return root / "accounts" / account / "session.json"


def status(root: Path, account: str | None) -> dict:
    label, doc = select(root, account)
    path = session_path(root, label)
    owner = doc["accounts"].get(label, {}).get("user_id")
    if path.is_symlink():
        state = "unsafe"
    elif not path.exists():
        state = "missing"
    elif not path.is_file() or path.stat().st_mode & 0o077:
        state = "unsafe"
    else:
        try:
            session = json.loads(path.read_text(encoding="utf-8"))
            if upstream.session_owner(session) != owner:
                state = "mismatch"
            else:
                state = upstream.session_state(session)
        except (ValueError, OverflowError):
            state = "invalid"
    return {"account": label, "configured": label in doc["accounts"], "state": state}


def write_private(path: Path, data: dict) -> None:
    write_bytes(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())


def write_bytes(path: Path, payload: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


@contextmanager
def locked(root: Path):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root / ".auth.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def login(root: Path, label: str, email: str, password: str) -> dict:
    owner, session = upstream.authenticate(email, password)
    with locked(root):
        # Reload after the network call so two logins cannot overwrite each other's config.
        label, doc = select(root, label)
        accounts = doc["accounts"]
        entry = accounts.setdefault(label, {})
        if entry.get("user_id", owner) != owner:
            raise ValueError("Login belongs to a different Beli user. Account left unchanged.")
        if any(k != label and v.get("user_id") == owner for k, v in accounts.items()):
            raise ValueError("That Beli user is already bound to another account.")
        path = session_path(root, label)
        if "user_id" not in entry and path.parent.exists() and any(path.parent.iterdir()):
            raise ValueError("Cannot bind a nonempty account directory with no verified owner.")
        (root / "accounts").mkdir(mode=0o700, exist_ok=True)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        if "user_id" not in entry:
            # Persist the identity first: an interrupted login can only leave a missing session.
            entry["user_id"] = owner
            write_private(root / "config.json", doc)
        write_private(path, session)
    return {"account": label, "state": "signed_in"}


def clear(root: Path, account: str | None, force: bool) -> dict:
    if not account or not force:
        raise ValueError("Clearing a local session requires --account and --force.")
    label, doc = select(root, account)
    if label not in doc["accounts"]:
        raise ValueError("Account is not configured.")
    with locked(root):
        select(root, label)
        session_path(root, label).unlink(missing_ok=True)
    return {"account": label, "state": "cleared"}
