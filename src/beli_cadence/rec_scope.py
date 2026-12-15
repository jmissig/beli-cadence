"""Recommendation search scope shared by preview, live requests and cache reads."""

import math

from .query import distance


def area_options(parser, *, offline=False):
    parser.add_argument("--locality", help="Exact Beli city (e.g. San Mateo, CA).")
    parser.add_argument("--near-lat", type=float)
    parser.add_argument("--near-lng", type=float)
    parser.add_argument("--radius-meters", type=float)
    parser.add_argument("--cuisine")
    parser.add_argument("--max-price", type=int, choices=range(1, 5))
    parser.add_argument("--not-been", action="store_true", help="Exclude visits known to Beli.")
    if offline:
        parser.add_argument("--page-size", type=int, help="Original search size (default 15).")
    else:
        parser.add_argument("--limit", type=int, default=15, help="First page size (1–50).")


def bounds(scope):
    lat, lng = scope["near_lat"], scope["near_lng"]
    angle = scope["radius_meters"] / 6371000
    dy = math.degrees(angle)
    if abs(lat) + dy >= 90:
        raise ValueError("Choose a search radius that does not cross a pole.")
    dx = math.degrees(math.asin(math.sin(angle) / math.cos(math.radians(lat))))
    if abs(lng) + dx > 180:
        raise ValueError("Choose a search radius that does not cross the date line.")
    return {
        "northLatitude": lat + dy,
        "southLatitude": lat - dy,
        "eastLongitude": lng + dx,
        "westLongitude": lng - dx,
    }


def search_scope(args):
    offline = args.command == "query"
    size = args.page_size if offline else args.limit
    coords = (args.near_lat, args.near_lng, args.radius_meters)
    near = any(v is not None for v in coords)
    if not near and args.locality is None:
        if offline and not (
            args.cuisine is not None or args.max_price or args.not_been or size is not None
        ):
            return None
        raise ValueError("Supply --locality or a center and radius.")
    if near and args.locality is not None:
        raise ValueError("Choose a city or a radius, not both.")
    if size is None:
        size = 15
    if not 1 <= size <= 50:
        raise ValueError("Page size must be between 1 and 50.")
    cuisine = args.cuisine.strip() if args.cuisine is not None else None
    if cuisine == "":
        raise ValueError("Cuisine cannot be blank.")
    scope = {
        "kind": "fetch",
        "category": args.category,
        "limit": size,
        "cuisine": cuisine,
        "max_price": args.max_price,
        "not_been": args.not_been,
    }
    if near:
        if None in coords or not (
            -90 < args.near_lat < 90
            and -180 <= args.near_lng <= 180
            and 0 < args.radius_meters < math.inf
        ):
            raise ValueError("Supply valid --near-lat, --near-lng and positive --radius-meters.")
        scope.update(
            near_lat=args.near_lat, near_lng=args.near_lng, radius_meters=args.radius_meters
        )
        bounds(scope)
    else:
        scope["locality"] = args.locality.strip()
        if not scope["locality"]:
            raise ValueError("City cannot be blank.")
    return scope


def canonical(scope):
    return {k: v.casefold() if k in ("locality", "cuisine") and v else v for k, v in scope.items()}


def trim_radius(scope, rows):
    kept = []
    unknown = 0
    for row in rows:
        lat, lng = row.get("lat"), row.get("lng")
        if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
            unknown += 1
            continue
        meters = distance(scope["near_lat"], scope["near_lng"], lat, lng)
        if meters <= scope["radius_meters"]:
            kept.append({**row, "distance_meters": round(meters, 1)})
    return {
        "rows": kept,
        "outside_radius": len(rows) - len(kept) - unknown,
        "missing_coordinates": unknown,
        "box_returned": len(rows),
    }
