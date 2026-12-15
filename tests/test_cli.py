import json
import socket
from importlib.metadata import version

import pytest
from beli import Export
from beli.models import Business, Ranking, User

from beli_cadence.cli import main
from beli_cadence.source import app_root


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("BELI_CADENCE_APP_SUPPORT_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("BELI_REFRESH_TOKEN", "never-echo-me")

    def reject(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", reject)
    monkeypatch.setattr(socket, "getaddrinfo", reject)


def test_clean_start(tmp_path, capsys):
    assert main(["source", "status"]) == 0
    assert "No accounts configured." in capsys.readouterr().out
    assert not (tmp_path / "app").exists()


@pytest.mark.parametrize("arg", ["--help", "--version"])
def test_information(arg, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main([arg])
    assert exc.value.code == 0
    assert "beli-cadence" in capsys.readouterr().out
    assert not (tmp_path / "app").exists()


def test_account_selection(tmp_path, capsys):
    config = tmp_path / "other.json"
    config.write_text('{"accounts":{"first":{"secret":"never-echo-me"},"second":{}}}')
    account = tmp_path / "app/accounts/second"
    (account / "raw").mkdir(parents=True)
    (account / "beli-cadence.sqlite").write_bytes(b"not a database")
    args = ["source", "status", "--config", str(config), "--format", "json"]
    assert main(args + ["--account", "second"]) == 0
    result = capsys.readouterr()
    assert not result.err and "never-echo-me" not in result.out
    assert json.loads(result.out)["accounts"] == [
        {"account": "second", "configured": True, "raw_present": True, "database_present": True}
    ]
    assert main(args) == 0
    first, second = json.loads(capsys.readouterr().out)["accounts"]
    assert first["account"] == "first" and not first["raw_present"]
    assert second["account"] == "second"


@pytest.mark.parametrize("doc", ["{", "[]", '{"accounts":{"A":{},"a":{}}}', '{"accounts":[] }'])
def test_bad_config(tmp_path, capsys, doc):
    path = tmp_path / "bad.json"
    path.write_text(doc)
    assert main(["source", "status", "--config", str(path)]) == 1
    assert capsys.readouterr().err.startswith("error:")


def test_bad_account(capsys):
    assert main(["source", "status", "--account", "../outside"]) == 1
    assert "Invalid account" in capsys.readouterr().err


def test_usage(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["source", "inspect"])
    assert exc.value.code == 2
    assert "required" in capsys.readouterr().err


def test_linux_root(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    assert str(app_root({"XDG_DATA_HOME": "/example"})) == "/example/beli-cadence"


def test_real_export_format(tmp_path, capsys):
    assert version("beli-client") == "0.2.0"
    export = Export(
        user=User(id="private-user"),
        rankings=[Ranking(id=1, business=Business(id=2, name="Private Place"), category="RES")],
        warnings=["sensitive error"],
    )
    path = tmp_path / "sample.json"
    export.write(path)
    original = path.read_bytes()
    args = ["source", "inspect", str(path)]
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "1 ranking · 0 bookmarks" in output
    assert "Possibly incomplete" in output and "sensitive" not in output
    assert main(args + ["--format", "json"]) == 0
    result = capsys.readouterr()
    assert not result.err and "private" not in result.out.lower() and "sensitive" not in result.out
    data = json.loads(result.out)
    assert data["rankings"] == data["warning_count"] == 1
    assert data["bookmarks"] == 0
    assert original == path.read_bytes()
    assert not (tmp_path / "app").exists()


def test_wrong_owner(tmp_path, capsys):
    path = tmp_path / "sample.json"
    Export(
        user=User(id="one"),
        rankings=[Ranking(id=1, user="two", business=Business(id=2, name="A"), category="RES")],
    ).write(path)
    assert main(["source", "inspect", str(path)]) == 1
    assert "identity" in capsys.readouterr().err


@pytest.mark.parametrize("data", [None, "never-echo-me", '{"schema":"beli-export/2"}'])
def test_invalid_export(tmp_path, capsys, data):
    path = tmp_path / "bad.json"
    if data is not None:
        path.write_text(data)
    assert main(["source", "inspect", str(path), "--format", "json"]) == 1
    result = capsys.readouterr()
    assert not result.out and "error:" in result.err and "never-echo-me" not in result.err


def test_missing_explicit_config(tmp_path, capsys):
    assert main(["source", "status", "--config", str(tmp_path / "missing")]) == 1
    assert "--config" in capsys.readouterr().err
