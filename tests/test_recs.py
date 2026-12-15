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
