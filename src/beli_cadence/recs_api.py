"""Two fixed read-only recommendation operations, separate from history ingest."""

import time

import httpx
from beli import Beli, BeliError
from beli._constants import DEFAULT_USER_AGENT, HOST_API, ORIGIN
from pydantic import BaseModel, Field, StrictBool

from .rec_scope import bounds, trim_radius
from .upstream import session_owner


class Venue(BaseModel):
    id: int
    name: str
    city: str | None = None
    neighborhood: str | None = None
    cuisines: list[str] | None = None
    price: int | None = None
    lat: float | None = None
    lng: float | None = None


class Score(BaseModel):
    business_id: int
    count: int | None = Field(default=None, ge=0)
    expected_percentile_score: float | None = Field(default=None, ge=0, le=10)


class Place(Score):
    business: Venue
    expected_percentile: float | None = Field(default=None, ge=0, le=10)


class Batch(BaseModel):
    personalized: StrictBool | None = None
    results: list[Score]


class Page(BaseModel):
    personalized: StrictBool | None = None
    results: list[Place]
    count: int = Field(ge=0)
    page: int = Field(ge=1, le=1)
    is_last_page: StrictBool


def request_for(owner, scope):
    body = {"user": owner, "category": scope["category"]}
    if scope["kind"] == "score":
        return "/api/rec-score/", {
            **body,
            "businesses": scope["venue_ids"],
            "avg_only": False,
            "return_expected_percentiles": True,
            "allow_databusinessfloat_fallback": True,
        }
    near = "near_lat" in scope
    filters = [] if near else [{"key": "CITY", "value": [scope["locality"]]}]
    if scope["cuisine"]:
        filters.append({"key": "CUISINE", "value": [scope["cuisine"]]})
    if scope["max_price"]:
        filters.append({"key": "PRICECODE", "value": list(range(1, scope["max_price"] + 1))})
    if scope["not_been"]:
        filters.append({"key": "HASBEEN", "value": False})
    return "/api/user-rec-scores/", {
        **body,
        "page": 1,
        "page_size": scope["limit"],
        "sort_method": "Score",
        "coords": f"{scope['near_lat']},{scope['near_lng']}" if near else None,
        "bounds": bounds(scope) if near else None,
        "filters": filters,
        "for_map_view": False,
        **({} if near else {"location_permission_disabled": True}),
    }


def normalize(data, scope):
    area = scope["kind"] == "fetch"
    response = Page.model_validate(data) if area else Batch.model_validate(data)
    rows = []
    seen = set()
    for item in response.results:
        if item.business_id in seen or item.business_id < 1:
            raise ValueError
        seen.add(item.business_id)
        if area:
            if item.business.id != item.business_id:
                raise ValueError
            venue = item.business.model_dump(exclude={"id"})
            score = item.expected_percentile
        else:
            venue = {}
            score = item.expected_percentile_score
        rows.append(
            {"venue_id": item.business_id, "rec_score": score, "rating_count": item.count, **venue}
        )
    if area and (len(rows) > scope["limit"] or len(rows) > response.count):
        raise ValueError
    if not area and not seen.issubset(scope["venue_ids"]):
        raise ValueError
    return {
        "personalized": response.personalized,
        **(trim_radius(scope, rows) if "near_lat" in scope else {"rows": rows}),
        "total_matching": response.count if area else None,
        "has_more": not response.is_last_page if area else None,
        "missing_ids": [i for i in scope.get("venue_ids", []) if i not in seen],
    }


def fetch(owner, session, scope):
    """Verify identity and perform one lookup. No automatic retries or redirects."""
    if session_owner(session) != owner:
        raise ValueError("Session identity mismatch.")
    path, body = request_for(owner, scope)
    try:
        with (
            httpx.Client(
                trust_env=False,
                timeout=30,
                event_hooks={"response": [httpx.Response.raise_for_status]},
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
            tokens = {"access": client.tokens.access, "refresh": client.tokens.refresh}
            if me.id != owner or session_owner(tokens) != owner:
                raise ValueError
            time.sleep(1)
            response = http.post(
                HOST_API + path,
                json=body,
                headers={
                    "Authorization": "Bearer " + tokens["access"],
                    "Origin": ORIGIN,
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Accept": "application/json",
                },
            )
            return normalize(response.json(), scope), tokens
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Beli returned HTTP {exc.response.status_code}; stopped.") from None
    except httpx.HTTPError:
        raise ValueError("Recommendation request failed; no retry.") from None
    except (BeliError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError("Cannot verify identity or recommendation response.") from None
