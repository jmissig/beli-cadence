import base64
import json
import socket

import pytest


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("BELI_CADENCE_APP_SUPPORT_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("BELI_REFRESH_TOKEN", "never-echo-me")

    def reject(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", reject)
    monkeypatch.setattr(socket, "getaddrinfo", reject)


def token(uid, exp=4102444800):
    payload = json.dumps({"user_id": uid, "exp": exp}).encode()
    return "synthetic." + base64.urlsafe_b64encode(payload).decode().rstrip("=") + ".fake"
