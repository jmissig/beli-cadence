import base64
import io
import json
import sys

import httpx
import pytest

from beli_cadence.cli import main


def token(uid, exp=4102444800):
    payload = json.dumps({"user_id": uid, "exp": exp}).encode()
    return "synthetic." + base64.urlsafe_b64encode(payload).decode().rstrip("=") + ".fake"


@pytest.fixture
def service(monkeypatch):
    state = {"id": "one", "calls": []}

    def handle(self, request):
        state["calls"].append(request.method)
        if request.method == "POST":
            assert json.loads(request.content) == {
                "email": "person@example.org",
                "password": "secret",
            }
            if state.get("deny"):
                return httpx.Response(403, json={"detail": "sensitive response"})
            return httpx.Response(
                200,
                json={
                    "access": token(state["id"]),
                    "refresh": token(state.get("refresh_id", state["id"])),
                },
            )
        assert request.method == "GET"
        assert token(state["id"]) in request.headers["authorization"]
        return httpx.Response(state.get("status", 200), json={"id": state.get("me", state["id"])})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr("beli._transport.time.sleep", lambda _: None)
    return state


def login(monkeypatch, label):
    monkeypatch.setattr(sys, "stdin", io.StringIO("secret\n"))
    return main(
        [
            "auth",
            "login",
            "--account",
            label,
            "--email",
            "person@example.org",
            "--password-stdin",
            "--format",
            "json",
        ]
    )


def test_two_accounts(service, tmp_path, monkeypatch, capsys):
    root = tmp_path / "app"
    root.mkdir()
    config = root / "config.json"
    config.write_text('{"keep":42,"accounts":{"a":{"custom":true}}}')
    assert login(monkeypatch, "a") == 0
    assert json.loads(capsys.readouterr().out) == {"account": "a", "state": "signed_in"}
    a = root / "accounts/a/session.json"
    b = root / "accounts/b/session.json"
    first = a.read_bytes()
    service["id"] = "two"
    assert login(monkeypatch, "b") == 0
    assert a.read_bytes() == first and b.read_bytes() != first
    doc = json.loads(config.read_text())
    assert doc == {
        "keep": 42,
        "accounts": {"a": {"custom": True, "user_id": "one"}, "b": {"user_id": "two"}},
    }
    for path in (config, b, a):
        assert path.stat().st_mode & 0o777 == 0o600
        assert "secret" not in path.read_text()
    assert main(["auth", "status"]) == 1
    assert main(["auth", "status", "--account", "a"]) == 0
    assert login(monkeypatch, "a") == 1
    assert a.read_bytes() == first
    assert login(monkeypatch, "c") == 1
    assert not (root / "accounts/c").exists()
    assert main(["auth", "clear", "--account", "a"]) == 1
    assert a.exists()
    database = a.parent / "beli-cadence.sqlite"
    database.write_bytes(b"fixture")
    assert main(["auth", "clear", "--force", "--account", "a"]) == 0
    assert not a.exists() and b.exists() and database.read_bytes() == b"fixture"
    assert json.loads(config.read_text()) == doc
    result = capsys.readouterr()
    assert "unexpired" in result.out and "different Beli user" in result.err
    assert "synthetic." not in result.out + result.err
    assert service["calls"] == ["POST", "GET"] * 4


@pytest.mark.parametrize(
    "changes,calls",
    [
        ({"deny": True}, 1),
        ({"status": 401}, 2),
        ({"status": 429}, 2),
        ({"me": "unrelated"}, 2),
        ({"refresh_id": "other"}, 1),
    ],
)
def test_rejected_login(service, tmp_path, monkeypatch, capsys, changes, calls):
    service.update(changes)
    assert login(monkeypatch, "test") == 1
    result = capsys.readouterr()
    assert not result.out and "error:" in result.err
    assert all(x not in result.err for x in ("sensitive", "secret", "synthetic.", "person@"))
    assert not (tmp_path / "app").exists()
    assert len(service["calls"]) == calls


@pytest.mark.parametrize(
    "options", [["--format", "json"], ["--no-input"], ["--non-interactive"], []]
)
def test_no_password_fallback(options, service, monkeypatch, tmp_path):
    monkeypatch.setenv("BELI_PASSWORD", "secret")
    monkeypatch.setattr(sys, "stdin", io.StringIO("secret"))
    assert (
        main(["auth", "login", "--email", "person@example.org", "--account", "example", *options])
        == 1
    )
    assert not (tmp_path / "app").exists() and not service["calls"]


@pytest.mark.parametrize(
    "state,session",
    [
        ("expired", {"access": token("id", 1), "refresh": token("id", 2)}),
        ("refreshable", {"access": token("id", 1), "refresh": token("id")}),
        ("mismatch", {"access": token("wrong"), "refresh": token("wrong")}),
        ("invalid", []),
        ("invalid", {"access": "bad"}),
        ("missing", None),
    ],
)
def test_offline_state(tmp_path, capsys, state, session):
    root = tmp_path / "app"
    path = root / "accounts/example/session.json"
    path.parent.mkdir(parents=True)
    (root / "config.json").write_text('{"accounts":{"example":{"user_id":"id"}}}')
    if session is not None:
        path.write_text(json.dumps(session))
        path.chmod(0o600)
    assert main(["auth", "status", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == state


def test_linked_account_rejected_before_login(tmp_path, service, monkeypatch):
    directory = tmp_path / "app/accounts"
    directory.mkdir(parents=True)
    (directory / "example").symlink_to(tmp_path)
    assert login(monkeypatch, "example") == 1
    assert service["calls"] == []


def test_prompted_login(service, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    answers = iter(["example", "person@example.org"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr("getpass.getpass", lambda prompt: "secret")
    assert main(["auth", "login"]) == 0
    assert service["calls"] == ["POST", "GET"]
    assert capsys.readouterr().out == "example: signed in; local session saved\n"


def test_session_permissions(service, monkeypatch, tmp_path, capsys):
    assert login(monkeypatch, "a") == 0
    capsys.readouterr()
    path = tmp_path / "app/accounts/a/session.json"
    path.chmod(0o644)
    assert main(["auth", "status", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "unsafe"
    assert service["calls"] == ["POST", "GET"]


def test_interrupted_save(service, monkeypatch, tmp_path):
    assert login(monkeypatch, "a") == 0
    path = tmp_path / "app/accounts/a/session.json"
    before = path.read_bytes()

    def fail(*args):
        raise OSError(28, "No space left")

    monkeypatch.setattr("beli_cadence.auth.os.replace", fail)
    assert login(monkeypatch, "a") == 1
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def test_existing_unbound_data(service, monkeypatch, tmp_path):
    directory = tmp_path / "app/accounts/example"
    directory.mkdir(parents=True)
    (directory / "beli-cadence.sqlite").write_bytes(b"existing")
    assert login(monkeypatch, "example") == 1
    assert not (directory / "session.json").exists()
    assert not (tmp_path / "app/config.json").exists()
