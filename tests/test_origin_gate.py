"""End-to-end: with no password, only llamawatch's own page may write or open
a WebSocket. Covers the three ways another web page could reach a localhost
dashboard: a cross-site WebSocket, a cross-site form post, and DNS rebinding."""
import sys

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from llamawatch import server as srv

EVIL = {"origin": "https://evil.example"}
OWN = {"origin": "http://testserver"}


@pytest.fixture
def client(monkeypatch):
    # Every route module binds its own is_auth_enabled; switch them all off.
    for name, mod in list(sys.modules.items()):
        if name.startswith("llamawatch") and "is_auth_enabled" in vars(mod):
            monkeypatch.setattr(mod, "is_auth_enabled", lambda: False)
    return TestClient(srv.app)


@pytest.mark.parametrize("path", ["/ws", "/ws/terminal/new", "/ws/chat/any"])
def test_foreign_page_cannot_open_websocket(client, path):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(path, headers=EVIL):
            pass
    assert exc.value.code == 1008
    assert exc.value.reason == "Not permitted"


def test_own_page_can_open_dashboard_websocket(client, monkeypatch):
    class _Hub:
        _registry = None

        async def run_poll_loop(self, websocket, *args, **kwargs):
            await websocket.send_json({"type": "full", "data": {}})

    monkeypatch.setattr(srv, "get_hub", lambda *a, **k: _Hub())
    with client.websocket_connect("/ws", headers=OWN) as ws:
        assert ws.receive_json()["type"] == "full"


def test_foreign_page_cannot_post_plain_text_job(client):
    """A cross-site form can only send text/plain, which request.json() would parse."""
    r = client.post("/api/jobs", content='{"name":"x","command":"id","schedule":"daily"}',
                    headers={**EVIL, "content-type": "text/plain"})
    assert r.status_code == 403
    assert r.json() == {"error": "Cross-site request refused"}


def test_cross_site_write_refused_on_every_method(client):
    for method in ("post", "put", "patch", "delete"):
        r = getattr(client, method)("/api/settings", headers=EVIL)
        assert r.status_code == 403, method


def test_rebinding_host_cannot_read_settings(client):
    r = client.get("/api/settings", headers={"host": "evil.example:8400"})
    assert r.status_code == 403
    assert "localhost" in r.json()["error"]


def test_own_page_can_still_read_and_write(client):
    assert client.get("/api/settings").status_code == 200
    r = client.post("/api/jobs", json={"name": "BAD NAME"}, headers=OWN)
    assert r.status_code == 400  # reached the handler: only the name was wrong
