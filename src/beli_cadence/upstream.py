"""Offline boundary for the upstream beli-client JSON export format."""

from pathlib import Path
from typing import Literal

from beli.models import Bookmark, Note, Photo, Ranking, User
from pydantic import AwareDatetime, BaseModel, Field, ValidationError


class Raw(BaseModel):
    rankings: list[Ranking]
    bookmarks: list[Bookmark]
    notes: list[Note]
    photos: list[Photo]


class Snapshot(BaseModel):
    schema_id: Literal["beli-export/1"] = Field(alias="schema")
    exported_at: AwareDatetime
    user: User
    raw: Raw
    warnings: list[str]


def inspect_export(path: Path) -> dict:
    """Summarize raw records, not flattened views. Never echo private fields or warnings."""
    try:
        snapshot = Snapshot.model_validate_json(path.read_bytes())
    except ValidationError:
        raise ValueError("Invalid export: expected beli-client JSON (beli-export/1).") from None
    raw = snapshot.raw
    if not snapshot.user.id.strip() or any(
        row.user is not None and row.user != snapshot.user.id for row in raw.rankings
    ):
        raise ValueError("Export has missing or inconsistent account identity.")
    return {
        "schema": snapshot.schema_id,
        "exported_at": snapshot.exported_at.isoformat(),
        "rankings": len(raw.rankings),
        "bookmarks": len(raw.bookmarks),
        "notes": len(raw.notes),
        "photos": len(raw.photos),
        "warning_count": len(snapshot.warnings),
    }


def session_owner(session: dict) -> str:
    """Require both tokens to describe the same account. Not signature verification."""
    from beli import BeliError, Tokens

    try:
        access, refresh = session["access"], session["refresh"]
        if not isinstance(access, str) or not isinstance(refresh, str):
            raise ValueError
        owner = Tokens(access=access).user_id
        if owner.strip() and owner == Tokens(refresh=refresh).user_id:
            return owner
    except (BeliError, ValueError, TypeError, KeyError):
        pass
    raise ValueError("Unrecognized or inconsistent Beli session.")


def session_state(session: dict) -> str:
    # Keep the pinned client's expiry rules at this boundary.
    from beli._auth import is_expired

    if not is_expired(session["access"]):
        return "unexpired"
    if not is_expired(session["refresh"], skew=0):
        return "refreshable"
    return "expired"


def authenticate(email: str, password: str) -> tuple[str, dict]:
    """Exchange explicit credentials in memory; never let upstream save unverified tokens."""
    import httpx
    from beli import Beli, BeliError

    if not email or not password:
        raise ValueError("Email and password are required.")
    try:
        # Stop before upstream's automatic 401 reauthentication or retry handling.
        with (
            httpx.Client(
                trust_env=False,
                timeout=30,
                event_hooks={"response": [httpx.Response.raise_for_status]},
            ) as http,
            Beli(
                email=email,
                password=password,
                http_client=http,
                discover_hosts=False,
                max_retries=0,
            ) as client,
        ):
            tokens = client.login()
            session = {"access": tokens.access, "refresh": tokens.refresh}
            owner = session_owner(session)
            if session_state(session) != "unexpired" or client.me().id != owner:
                raise ValueError
            return owner, session
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Beli denied the request (HTTP {exc.response.status_code}).") from None
    except httpx.HTTPError:
        raise ValueError("Could not reach Beli. Check the connection.") from None
    except (BeliError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError("Could not verify the Beli login response.") from None
