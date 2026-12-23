"""Adapter boundary for the upstream beli-client JSON export format."""

from pathlib import Path
from typing import Literal

from beli import CATEGORY_NAMES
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
    cadence_categories: list[str] | None = None


def parse_export(payload: bytes) -> Snapshot:
    try:
        snapshot = Snapshot.model_validate_json(payload)
    except ValidationError:
        raise ValueError("Invalid export: expected beli-client JSON (beli-export/1).") from None
    raw = snapshot.raw
    if not snapshot.user.id.strip() or any(
        row.user is not None and row.user != snapshot.user.id for row in (*raw.rankings, *raw.notes)
    ):
        raise ValueError("Export has missing or inconsistent account identity.")
    return snapshot


def inspect_export(path: Path) -> dict:
    """Summarize raw records, not flattened views. Never echo private fields or warnings."""
    snapshot = parse_export(path.read_bytes())
    raw = snapshot.raw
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


def categories_for(selected: list[str] | None, discover: bool) -> list[str] | None:
    if discover or selected is None:
        return None
    codes = list(dict.fromkeys(selected))
    if not codes or not set(codes) <= CATEGORY_NAMES.keys():
        raise ValueError("Choose --category from: " + ", ".join(CATEGORY_NAMES))
    return codes


def budget(categories):
    # identity, notes, two lists per category, optional account-settings read
    return 3 + 2 * len(CATEGORY_NAMES) if categories is None else 2 + 2 * len(categories)


def fetch_snapshot(owner: str, session: dict, categories: list[str] | None) -> tuple[bytes, dict]:
    """Fetch one bounded category snapshot. Never pass credentials via defaults."""
    import json

    import httpx
    from beli import Beli, BeliError, Export

    if session_owner(session) != owner or session_state(session) == "expired":
        raise ValueError("A matching, unexpired session is required.")

    reads = refreshes = 0
    limit = budget(categories)
    section = "identity"

    def bound(request: httpx.Request) -> None:
        nonlocal reads, refreshes
        if request.method == "GET":
            reads += 1
        elif request.method == "POST" and request.url.path == "/api/token/refresh/":
            refreshes += 1
        else:
            raise ValueError
        if reads > limit or refreshes > 1:
            raise ValueError

    def check(response: httpx.Response) -> None:
        response.raise_for_status()
        if response.request.method != "GET" or section in {"identity", "settings"}:
            return
        response.read()
        data = response.json()
        if isinstance(data, list):
            return
        if not isinstance(data, dict) or data.get("next") or data.get("previous"):
            raise ValueError
        if isinstance(data.get("results"), list):
            if data.get("count", len(data["results"])) != len(data["results"]):
                raise ValueError
            return
        # Beli also returns bookmarks grouped by display name.
        if (
            section != "bookmarks"
            or not data
            or not all(isinstance(group, list) for group in data.values())
        ):
            raise ValueError

    try:
        with (
            httpx.Client(
                trust_env=False, timeout=30, event_hooks={"request": [bound], "response": [check]}
            ) as http,
            Beli(
                access_token=session["access"],
                refresh_token=session["refresh"],
                http_client=http,
                discover_hosts=False,
                max_retries=0,
            ) as client,
        ):
            me = client.me()
            updated = {"access": client.tokens.access, "refresh": client.tokens.refresh}
            if me.id != owner or session_owner(updated) != owner:
                raise ValueError
            if categories is None:
                section = "settings"
                categories = list(dict.fromkeys(c.code for c in client.categories()))
                if not categories or not set(categories) <= CATEGORY_NAMES.keys():
                    raise ValueError
            section = "rankings"
            rankings = []
            for code in categories:
                batch = client.rankings.list(code)
                if any(item.category != code for item in batch):
                    raise ValueError
                rankings.extend(batch)
            section = "notes"
            notes = client.notes.list()
            section = "bookmarks"
            bookmarks = []
            for code in categories:
                for item in client.bookmarks.list(code):
                    if item.category not in (None, code):
                        raise ValueError
                    bookmarks.append(item.model_copy(update={"category": code}))
            places = {item.business.id for item in (*rankings, *bookmarks)}
            export = Export(
                user=User(id=owner),
                rankings=rankings,
                bookmarks=bookmarks,
                notes=[note for note in notes if note.business in places],
            )
            doc = export.to_dict()
            doc["cadence_categories"] = categories
            payload = json.dumps(doc, allow_nan=False).encode()
            return payload, updated
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Beli returned HTTP {exc.response.status_code}; stopped.") from None
    except httpx.HTTPError:
        raise ValueError("Beli request failed; stopped without retry.") from None
    except (BeliError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError("Incomplete or inconsistent Beli response; no snapshot saved.") from None
