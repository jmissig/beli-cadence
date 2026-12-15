import json

import httpx
import pytest
from conftest import token

from beli_cadence.cli import main

FETCH = ["recs", "fetch", "--account", "a", "--locality", "San Mateo, CA"]
BATCH = ["recs", "score", "--account", "a", "--venue-id", "10", "--venue-id", "11"]
QUERY = ["query", "recommendations", "--account", "a", "--format", "json"]


@pytest.fixture
def source(tmp_path, monkeypatch):
    root = tmp_path / "app"
    folder = root / "accounts/a"
    folder.mkdir(parents=True)
    (root / "config.json").write_text('{"accounts":{"a":{"user_id":"one"},"b":{"user_id":"two"}}}')
    session = folder / "session.json"
    session.write_text(json.dumps({"access": token("one"), "refresh": token("one")}))
    session.chmod(0o600)
    state = {
        "calls": [],
        "owner": "one",
        "status": 200,
        "data": {
            "personalized": False,
            "page": 1,
            "is_last_page": False,
            "count": 50,
            "results": [
                {
                    "business_id": 10,
                    "expected_percentile": 8.5,
                    "count": 12,
                    "business": {"name": "Cafe", "id": 10, "private": "sensitive"},
                },
                {"business_id": 11, "business": {"name": "Bar", "id": 11}},
            ],
        },
    }

    def mock(self, request):
        state["calls"].append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"id": state["owner"]})
        assert request.method == "POST"
        assert json.loads(request.content)["user"] == "one"
        return httpx.Response(state["status"], json=state["data"])

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", mock)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return state


def test_page_and_batch(source, capsys, tmp_path):
    assert main([*FETCH, "--not-been", "--live"]) == 0
    assert "not personalized" in capsys.readouterr().out
    request = source["calls"][-1]
    assert request.url.path == "/api/user-rec-scores/"
    assert json.loads(request.content)["filters"][-1] == {"key": "HASBEEN", "value": False}
    source["data"] = {
        "results": [{"business_id": 10, "expected_percentile": 91, "expected_percentile_score": 0}]
    }
    assert main([*BATCH, "--live", "--format", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["personalized"] is None and result["missing_ids"] == [11]
    assert result["rows"][0]["rec_score"] == 0
    assert main([*QUERY, "--min-score", "8"]) == 0
    area = json.loads(capsys.readouterr().out)
    assert area["matched"] == 1 and area["rows"][0]["rec_score"] == 8.5
    assert main([*QUERY, "--venue-id", "10"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"][0]["rec_score"] == 0
    assert main([*QUERY, "--locality", "Other"]) == 1
    assert main(["query", "recommendations", "--account", "b"]) == 1
    assert len(source["calls"]) == 4
    for path in (tmp_path / "app/accounts/a/recommendations").glob("*.json"):
        assert path.stat().st_mode & 0o777 == 0o600
        assert "sensitive" not in path.read_text() and "synthetic." not in path.read_text()


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_no_retry(source, status, capsys):
    source.update(status=status, data={"detail": "sensitive"})
    assert main([*FETCH, "--live"]) == 1
    assert "sensitive" not in capsys.readouterr().err
    assert main(QUERY) == 1
    assert len(source["calls"]) == 2


def test_preview_and_mismatch(source):
    assert main(FETCH) == 0
    assert main(BATCH) == 0
    assert main([*FETCH, "--limit", "51", "--live"]) == 1
    assert not source["calls"]
    source["owner"] = "two"
    assert main([*FETCH, "--live"]) == 1
    assert len(source["calls"]) == 1


def test_empty_and_malformed(source, capsys):
    source["data"].update(results=[], count=0, is_last_page=True)
    assert main([*FETCH, "--live"]) == 0
    source["data"] = {"results": [{"business_id": 22}]}
    assert main([*BATCH, "--live"]) == 1
    assert main([*FETCH, "--live"]) == 1
    capsys.readouterr()
    assert main(QUERY) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == []


NEAR = ["--near-lat", "37.5", "--near-lng", "-122.3", "--radius-meters", "1000"]
CITY = ["--locality", "San Mateo, CA"]


def test_radius(source, capsys):
    source["data"]["results"][0]["business"].update(city="Belmont", lat=37.505, lng=-122.3)
    source["data"]["results"][1]["business"].update(lat=37.508, lng=-122.29)
    source["data"]["results"].append({"business_id": 12, "business": {"name": "Unknown", "id": 12}})
    assert main([*FETCH[:-2], *NEAR, "--live", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["outside_radius"] == data["missing_coordinates"] == 1
    assert data["returned"] == 1 and data["box_returned"] == 3
    assert data["rows"][0]["city"] == "Belmont"
    assert 550 < data["rows"][0]["distance_meters"] < 560
    body = json.loads(source["calls"][-1].content)
    assert body["coords"] == "37.5,-122.3" and not body["filters"]
    assert body["bounds"]["eastLongitude"] > -122.29
    assert body["bounds"]["northLatitude"] > 37.508
    assert main([*QUERY, *NEAR]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == data["rows"]
    assert main([*QUERY, *NEAR[:-1], "900"]) == 1
    assert len(source["calls"]) == 2


@pytest.mark.parametrize(
    "area",
    [
        [],
        NEAR[:2],
        NEAR + CITY,
        NEAR[:-1] + ["-1"],
        NEAR[:-1] + ["inf"],
        ["--near-lat", "89.999", *NEAR[2:]],
        ["--near-lat", "0", "--near-lng", "180", *NEAR[4:]],
    ],
)
def test_bad_area(source, area):
    assert main([*FETCH[:-2], *area, "--live"]) == 1
    assert not source["calls"]


def test_exact_cache_scope_and_age(source, tmp_path, capsys):
    filters = ["--not-been", "--max-price", "2", "--cuisine", "Italian"]
    assert main([*FETCH, *filters, "--limit", "21", "--live"]) == 0
    file = next((tmp_path / "app/accounts/a/recommendations").glob("*.json"))
    doc = json.loads(file.read_text())
    doc["fetched_at"] = "2020-01-01T00:00:00Z"
    file.write_text(json.dumps(doc))
    args = [*QUERY, *CITY, "--page-size", "21"]
    for incomplete in [args, args + filters[1:], QUERY + CITY + filters, args + filters[:-2]]:
        assert main(incomplete) == 1
    capsys.readouterr()
    assert main([*args, *filters, "--limit", "1"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["returned"] == 1 and result["stale"] and result["age_seconds"] > 86400
    source["data"] = {"results": [{"business_id": 10, "expected_percentile_score": 9.2}]}
    assert main([*BATCH, "--live"]) == 0
    capsys.readouterr()
    assert main([*QUERY, "--batch"]) == 0
    row = json.loads(capsys.readouterr().out)["rows"][0]
    assert row["name"] == "Cafe" and row["name_as_of"] == doc["fetched_at"]
    assert len(source["calls"]) == 4


JOINT = ["--account", "a", "--account", "b", *CITY, "--format", "json"]
BOTH = ["--live", "--confirm-consent"]


@pytest.fixture
def pair(source, tmp_path, monkeypatch):
    from beli_cadence import recs_api

    folder = tmp_path / "app/accounts/b"
    folder.mkdir()
    path = folder / "session.json"
    path.write_text(json.dumps({"access": token("two"), "refresh": token("two")}))
    path.chmod(0o600)
    calls = []

    def fetch(owner, session, scope):
        assert session["access"] == token(owner)
        calls.append((owner, scope))
        if scope["kind"] == "fetch":
            ids = [10, 11] if owner == "one" else [11, 12]
            data = {
                "personalized": owner == "one",
                "count": 2,
                "page": 1,
                "is_last_page": True,
                "results": [
                    {
                        "business_id": i,
                        "business": {"id": i, "name": f"Cafe {i}"},
                        "expected_percentile": 7,
                    }
                    for i in ids
                ],
            }
        else:
            ids = [10, 11] if owner == "one" else [10, 11, 12]
            data = {
                "results": [
                    {"business_id": i, "expected_percentile_score": 0 if owner == "one" else None}
                    for i in ids
                ]
            }
        return recs_api.normalize(data, scope), session

    monkeypatch.setattr(recs_api, "fetch", fetch)
    return calls


def test_joint_requires_consent_and_preflights(pair, tmp_path, capsys):
    args = ["recs", "joint", *JOINT]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["max_candidates"] == 30
    assert main([*args, "--live"]) == 1
    assert main(["query", "joint", *JOINT]) == 1
    assert main([*args, "--account", "b", *BOTH]) == 1
    (tmp_path / "app/accounts/b/session.json").write_text("{}")
    assert main([*args, *BOTH]) == 1
    assert not pair


def test_joint_union_and_offline_replay(pair, capsys, tmp_path):
    assert main(["recs", "joint", *JOINT, *BOTH]) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(pair) == 4
    assert [scope["venue_ids"] for _, scope in pair[2:]] == [[10, 11, 12], [10, 11, 12]]
    assert [r["venue_id"] for r in result["rows"]] == [10, 11, 12]
    assert result["observations"]["a"]["personalized"] is True
    assert result["observations"]["b"]["personalized"] is False
    assert result["observations"]["a"]["batch_personalized"] is None
    assert result["rows"][0]["scores"]["a"]["rec_score"] == 0
    assert result["rows"][2]["scores"]["a"]["batch_missing"]
    assert result["rows"][2]["scores"]["b"]["rec_score"] is None
    assert not result["rows"][2]["scores"]["b"]["batch_missing"]
    assert main(["query", "joint", *JOINT, "--confirm-consent"]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == result["rows"]
    assert main(QUERY) == 1
    assert main(["query", "joint", *JOINT, "--confirm-consent", "--not-been"]) == 1
    assert len(pair) == 4
    a = next((tmp_path / "app/accounts/a/recommendations").glob("*.json"))
    assert "Cafe 12" not in a.read_text()
    a.rename(a.with_suffix(".hidden"))
    assert main(["query", "joint", *JOINT, "--confirm-consent"]) == 1


def test_joint_interruption(pair, monkeypatch, tmp_path):
    from beli_cadence import recs_api

    real = recs_api.fetch

    def stop(owner, session, scope):
        if owner == "two" and scope["kind"] == "score":
            raise ValueError("unavailable")
        return real(owner, session, scope)

    monkeypatch.setattr(recs_api, "fetch", stop)
    assert main(["recs", "joint", *JOINT, *BOTH]) == 1
    assert not list((tmp_path / "app/accounts").glob("*/recommendations/*.json"))


def test_empty_joint_skips_batches(pair, monkeypatch, capsys):
    from beli_cadence import recs_api

    def empty(owner, session, scope):
        pair.append(owner)
        assert scope["kind"] == "fetch"
        return recs_api.normalize(
            {"page": 1, "results": [], "is_last_page": True, "count": 0}, scope
        ), session

    monkeypatch.setattr(recs_api, "fetch", empty)
    assert main(["recs", "joint", *JOINT, *BOTH]) == 0
    assert json.loads(capsys.readouterr().out)["returned"] == 0
    assert main(["query", "joint", *JOINT, "--confirm-consent"]) == 0
    assert json.loads(capsys.readouterr().out)["returned"] == 0
    assert pair == ["one", "two"]
