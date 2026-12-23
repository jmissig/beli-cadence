import json
import sqlite3
from contextlib import closing
from datetime import datetime

import httpx
import pytest
from beli import Export
from beli.models import Bookmark, Business, Ranking, User
from conftest import token

from beli_cadence.cli import main


@pytest.fixture
def account(tmp_path):
    root = tmp_path / "app"
    a = root / "accounts/a"
    a.mkdir(parents=True)
    (root / "config.json").write_text('{"accounts":{"a":{"user_id":"one"},"b":{"user_id":"two"}}}')
    return a


def sample(path, owner="one", year=2025, reverse=False, warnings=None):
    places = [Business(id=i, name=f"private {i}") for i in (1, 2)]
    if reverse:
        places.reverse()
    Export(
        user=User(id=owner),
        exported_at=datetime.fromisoformat(f"{year}-04-01T01:00:00+00:00"),
        rankings=[Ranking(id=p.id, category="RES", business=p, score=8) for p in places],
        warnings=warnings or [],
        bookmarks=[Bookmark(business=places[0])],
    ).write(path)
    return ["db", "import", str(path), "--account", "a"]


def stats(capsys):
    capsys.readouterr()
    assert main(["db", "stats", "--account", "a", "--format", "json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_replay_and_reordering(account, tmp_path, capsys):
    file = tmp_path / "export.json"
    assert main(sample(file)) == 0
    assert main(sample(file, year=2026, reverse=True)) == 0
    assert main(sample(file, year=2024)) == 0
    assert main(sample(file, year=2024)) == 0
    assert "private" not in capsys.readouterr().out
    result = stats(capsys)
    assert result["snapshots"] == 3 and result["exported_at"].startswith("2026")
    assert result["last_fetched_at"] is None
    assert len(list((account / "raw").glob("*.raw.json"))) == 3
    assert not (account.parent / "b").exists()
    db = account / "beli-cadence.sqlite"
    assert db.stat().st_mode & 0o777 == 0o600
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("""SELECT place FROM rankings JOIN snapshots ON snapshot=id
           WHERE position=1 ORDER BY exported_at""").fetchall() == [(1,), (1,), (2,)]
    db.rename(tmp_path / "old.sqlite")
    for _ in range(2):
        assert main(["db", "import-raw", "--account", "a"]) == 0
        assert stats(capsys)["snapshots"] == 3


def test_reject_invalid_and_partial(account, tmp_path, capsys):
    file = tmp_path / "input.json"
    assert main(sample(file)) == 0
    before = stats(capsys)
    assert main(sample(file, owner="two")) == 1
    assert main(sample(file, warnings=["sensitive"])) == 1
    args = sample(file)
    data = json.loads(file.read_bytes())
    data["user"]["access_token"] = "sensitive"
    file.write_text(json.dumps(data))
    assert main(args) == 1
    assert "sensitive" not in capsys.readouterr().err
    assert stats(capsys) == before
    next((account / "raw").glob("*.raw.json")).write_text("{}")
    assert main(["db", "import-raw", "--account", "a"]) == 1
    assert stats(capsys) == before


def test_dry_run(account, capsys):
    assert main(["ingest", "--account", "a"]) == 0
    assert "No changes" in capsys.readouterr().out
    assert main(["ingest", "--account", "a", "--live"]) == 1
    assert main(["db", "stats", "--account", "a"]) == 1
    assert not list(account.iterdir())


@pytest.fixture
def fake(account, monkeypatch):
    path = account / "session.json"
    path.write_text(json.dumps({"access": token("one"), "refresh": token("one")}))
    path.chmod(0o600)
    state = {
        "calls": [],
        "responses": [
            {"id": "one"},
            [
                {
                    "id": 1,
                    "user": "one",
                    "category": "RES",
                    "business": {"id": 2, "name": "Private"},
                    "visit_dates": ["2025-12-01"],
                }
            ],
            [{"business": 2, "value": "private note"}],
            {"Restaurants": [{"business": {"id": 3, "name": "Bookmarked"}}]},
        ],
    }

    def request(self, req):
        assert "never-echo-me" not in str(req.headers)
        state["calls"].append(req.method)
        if req.method == "POST":
            return httpx.Response(200, json={"access": token("one")})
        payload = state["responses"].pop(0)
        if isinstance(payload, int):
            return httpx.Response(payload, json={"detail": "private failure"})
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", request)
    monkeypatch.setattr("beli._transport.time.sleep", lambda _: None)
    return state


LIVE = ["ingest", "--account", "a", "--live"]
RESTAURANTS = [*LIVE, "--category", "RES"]


@pytest.mark.parametrize("refresh", [True, False])
def test_capture(account, fake, capsys, refresh):
    if refresh:
        (account / "session.json").write_text(
            json.dumps({"access": token("one", 1), "refresh": token("one")})
        )
    assert main(RESTAURANTS) == 0
    assert fake["calls"] == (["POST"] if refresh else []) + ["GET"] * 4
    assert "private" not in capsys.readouterr().out.lower()
    row = stats(capsys)
    assert row["rankings"] == row["notes"] == row["visits"] == row["bookmarks"] == 1
    assert row["latest_visit"] == "2025-12-01" and row["last_fetched_at"]
    assert "synthetic." not in next((account / "raw").glob("*.raw.json")).read_text()


@pytest.mark.parametrize(
    "index,value",
    [
        (0, {"id": "wrong"}),
        (1, 401),
        (1, 429),
        (2, {"results": [], "next": "more"}),
        (3, {}),
        (3, 403),
    ],
)
def test_stop_on_failure(account, tmp_path, fake, capsys, index, value):
    assert main(sample(tmp_path / "in.json")) == 0
    before = stats(capsys)
    fake["responses"][index] = value
    assert main(RESTAURANTS) == 1
    assert "private" not in capsys.readouterr().err
    assert fake["calls"] == ["GET"] * (index + 1)
    assert stats(capsys) == before


def test_interrupted_import_is_replayable(account, tmp_path, monkeypatch, capsys):
    from beli_cadence import cache

    file = tmp_path / "in.json"
    assert main(sample(file)) == 0
    before = stats(capsys)
    real_insert = cache.insert

    def interrupt(*args):
        real_insert(*args)
        raise sqlite3.OperationalError("interruption")

    with monkeypatch.context() as patch:
        patch.setattr(cache, "insert", interrupt)
        assert main(sample(file, year=2026)) == 1
    assert stats(capsys) == before
    assert main(["db", "import-raw", "--account", "a"]) == 0
    assert stats(capsys)["snapshots"] == 2


def test_orphaned_snapshot(account, tmp_path, capsys):
    assert main(sample(tmp_path / "in.json")) == 0
    (account / "raw/orphan.raw.json").write_bytes(b"{}")
    assert main(["db", "import-raw", "--account", "a"]) == 1
    assert stats(capsys)["snapshots"] == 1


def test_cross_account_database(account, tmp_path, capsys, fake):
    assert main(sample(tmp_path / "in.json")) == 0
    other = account.parent / "b"
    other.mkdir()
    (account / "beli-cadence.sqlite").rename(other / "beli-cadence.sqlite")
    args = sample(tmp_path / "other.json", owner="two")
    args[-1] = "b"
    assert main(args) == 1
    assert not (other / "raw").exists()
    assert main(["db", "stats", "--account", "b"]) == 1
    assert "does not match" in capsys.readouterr().err


def query(capsys, verb, *flags):
    capsys.readouterr()
    assert main(["query", verb, "--account", "a", "--format", "json", *flags]) == 0
    result = capsys.readouterr()
    assert not result.err
    return json.loads(result.out)


def test_queries(account, tmp_path, capsys):
    cafe = Business(
        id=12,
        name="Cafe",
        city="San Mateo",
        country="US",
        price=2,
        lat=37.55,
        lng=-122.3,
        cuisines=["French"],
        place_id="test-place",
    )
    file = tmp_path / "data.json"
    Export(
        user=User(id="one"),
        rankings=[
            Ranking(
                id=9,
                category="COF",
                business=cafe,
                score=8.7,
                created_dt="2026-01-01T00:00:00Z",
                visit_dates=["2025-02-01", "2025-01-01"],
            ),
            Ranking(id=5, category="COF", business=Business(id=3, name="C"), score=7.6),
        ],
        bookmarks=[Bookmark(category="COF", business=Business(id=8, name="Alpha"))],
    ).write(file)
    assert main(["db", "import", str(file), "--account", "a"]) == 0
    result = query(capsys, "venues", "--limit", "1")
    assert result["total"] == 3 and result["returned"] == 1
    assert result["rows"][0]["name"] == "Alpha"
    ranked = query(
        capsys,
        "rankings",
        "--category",
        "cof",
        "--min-score",
        "8",
        "--price",
        "2",
        "--locality",
        "san mateo",
        "--country",
        "us",
        "--cuisine",
        "french",
        "--near-lat",
        "37.55",
        "--near-lng",
        "-122.3",
        "--radius-meters",
        "10",
    )
    (row,) = ranked["rows"]
    assert row["rank"] == 1 and row["venue_id"] == 12 and row["distance_meters"] == 0
    assert row["google_place_id"] == "test-place" and row["ranked_at"].startswith("2026")
    assert query(capsys, "rankings", "--max-score", "8")["rows"][0]["venue_id"] == 3
    assert query(capsys, "bookmarks")["rows"][0]["personal_score"] is None
    assert query(capsys, "bookmarks", "--min-score", "0")["total"] == 0
    assert query(capsys, "venues", "--locality", "Burlingame")["total"] == 0
    assert (
        query(capsys, "venues", "--near-lat", "37", "--near-lng", "-122", "--radius-meters", "1")[
            "total"
        ]
        == 0
    )
    visits = query(capsys, "visits", "--venue-id", "12")
    assert [r["visit_date"] for r in visits["rows"]] == ["2025-02-01", "2025-01-01"]
    assert main(["query", "visits", "--account", "a"]) == 0
    assert "2025-02-01 · COF · Cafe" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["--near-lat", "1"],
        ["--limit", "0"],
        ["--min-score", "11"],
        ["--max-score", "nan"],
        ["--min-score", "5", "--max-score", "3"],
    ],
)
def test_bad_filter(account, args, capsys):
    assert main(["query", "venues", "--account", "a", *args]) == 1
    assert "error:" in capsys.readouterr().err


def legacy(account, file):
    from beli_cadence.cache import preserve

    sample(file)
    key = preserve(account, "a", "file", file.read_bytes())
    path = account / "beli-cadence.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        PRAGMA user_version=1;
        CREATE TABLE identity(owner TEXT);
        INSERT INTO identity VALUES ('one');
        CREATE TABLE snapshots(id TEXT PRIMARY KEY,source TEXT,exported_at TEXT,imported_at TEXT);
        CREATE TABLE rankings(snapshot TEXT,category TEXT,place INTEGER,name TEXT,
                              position INTEGER,score REAL);
        CREATE TABLE visits(snapshot TEXT,category TEXT,place INTEGER,visit_date TEXT);
        CREATE TABLE notes(snapshot TEXT,place INTEGER,note TEXT);
        CREATE TABLE bookmarks(snapshot TEXT,category TEXT,place INTEGER,name TEXT);
        """)
        db.execute("INSERT INTO snapshots VALUES (?,'file','2025-04-01','original')", (key,))
        db.executemany(
            "INSERT INTO rankings VALUES (?,'RES',?,?,?,8)",
            [(key, i, f"private {i}", i) for i in (1, 2)],
        )
        db.execute("INSERT INTO bookmarks VALUES (?,NULL,1,'private 1')", (key,))
    return path


def test_migrate_v1(account, tmp_path, capsys):
    legacy(account, tmp_path / "input.json")
    assert main(["query", "venues", "--account", "a"]) == 1
    for _ in range(2):
        assert main(["db", "migrate", "--account", "a"]) == 0
        after = stats(capsys)
        assert after["schema_version"] == 2 and after["imported_at"] == "original"
        assert query(capsys, "rankings")["total"] == 2
        assert query(capsys, "bookmarks")["rows"][0]["category"] == "UNKNOWN"


def test_migration_rollback(account, tmp_path, capsys):
    path = legacy(account, tmp_path / "input.json")
    next((account / "raw").glob("*.raw.json")).write_text("{}")
    assert main(["db", "migrate", "--account", "a"]) == 1
    assert stats(capsys)["schema_version"] == 1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT name FROM rankings ORDER BY place").fetchall() == [
            ("private 1",),
            ("private 2",),
        ]


def test_selective_refresh(account, fake, capsys):
    assert main(RESTAURANTS) == 0
    fake["responses"] = [
        {"id": "one"},
        [],
        [],
        {"Coffee": [{"business": {"id": 17, "name": "Coffee"}}]},
    ]
    assert main([*LIVE, "--category", "COF", "--category", "cof"]) == 0
    assert len(fake["calls"]) == 8
    assert query(capsys, "rankings")["total"] == 1
    assert query(capsys, "bookmarks")["total"] == 2
    fake["responses"] = [{"id": "one"}, [], [], []]
    assert main([*LIVE, "--category", "COF"]) == 0
    assert query(capsys, "bookmarks")["total"] == 1
    result = query(capsys, "venues", "--category", "COF", "--category", "BAR")
    assert result["total"] == 0 and result["uncached_categories"] == ["BAR"]
    assert result["scopes"][0]["category"] == "COF"


@pytest.mark.parametrize(
    "flags,discover",
    [([], True), (["--all-categories"], True), (["--category", "RES", "--category", "BAR"], False)],
)
def test_multicategory(account, fake, capsys, flags, discover):
    assert main(["ingest", "--account", "a", *flags, "--format", "json"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["scope"] == ("all enabled" if discover else ["RES", "BAR"])
    assert preview["max_reads"] == (13 if discover else 6)
    assert not fake["calls"]
    replies = fake["responses"]
    replies.insert(2, [{"id": 3, "category": "BAR", "business": {"id": 4, "name": "Test Bar"}}])
    replies.append([])
    if discover:
        replies.insert(1, {"categories": [{"code": "RES"}, {"code": "BAR"}]})
    assert main([*LIVE, *flags]) == 0
    assert len(fake["calls"]) == (7 if discover else 6)
    assert stats(capsys)["categories"] == ["BAR", "RES"]
    assert query(capsys, "rankings", "--category", "BAR")["rows"][0]["name"] == "Test Bar"


@pytest.mark.parametrize("flags", [[], ["--all-categories"]])
def test_discovery_failure(account, fake, flags):
    fake["responses"] = [{"id": "one"}, {"categories": []}]
    assert main([*LIVE, *flags]) == 1
    assert len(fake["calls"]) == 2
    assert not (account / "raw").exists()
