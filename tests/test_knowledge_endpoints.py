"""Tests for the Knowledge-page endpoints:
- the removed personal panels stay removed
- GET /api/docs/tree
- GET /api/docs/file
"""

import os
import json
import tempfile
from pathlib import Path
from unittest import mock

import pytest

import llamawatch.config as config_mod


# ── fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def auth_disabled_config(tmp_path):
    """Load a tmp config with auth disabled for every test in this module.

    These endpoints (/api/docs/*) sit behind the auth
    middleware, which returns 401 unless the loaded config disables auth.
    """
    defaults = {
        "port": 8451,
        "host": "0.0.0.0",
        "auth_enabled": False,
        "auth_password_hash": "",
        "widgets": {"enabled": []},
        "services": [],
        "model_names": {},
    }
    (tmp_path / "config.json").write_text(json.dumps(defaults))
    config_mod.reset_config()
    config_mod.load_config(config_dir=tmp_path)
    import llamawatch.server as srv
    srv._config = config_mod.load_config()
    yield tmp_path
    config_mod.reset_config()


# ── helpers ────────────────────────────────────────────────────────────────

def _safe_cwd():
    try:
        return os.getcwd()
    except FileNotFoundError:
        safe = tempfile.gettempdir()
        os.chdir(safe)
        return safe


# ── removed panels ───────────────────────────────────────────────────────

@pytest.mark.parametrize("path", [
    "/api/press-room/search",
    "/api/library/hub-search?q=x",
    "/api/library/search?q=x",
    "/api/library/shelves",
    "/api/knowledge/sources",
])
def test_personal_panel_routes_are_gone(path):
    """The news feed and library panels are not part of the public package."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    from llamawatch.server import app

    assert TestClient(app).get(path).status_code == 404


# ── docs tree ─────────────────────────────────────────────────────────────

def test_docs_tree_lists_md_files():
    """Tree endpoint lists .md files under roots."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "notes.md").write_text("# Notes")
        (root / "sub").mkdir()
        (root / "sub" / "deep.md").write_text("# Deep")
        (root / "ignore.py").write_text("# not markdown")

        fake_roots = [(root, "Test")]
        with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
            client = TestClient(app)
            resp = client.get("/api/docs/tree")

    assert resp.status_code == 200
    data = resp.json()
    names = [f["name"] for f in data["files"]]
    assert "notes.md" in names
    assert "deep.md" in names
    assert "ignore.py" not in names
    assert data["total"] == 2


def test_docs_tree_skips_hidden_dirs():
    """Tree skips directories in _DOCS_SKIP."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "ok.md").write_text("ok")
        (root / ".git").mkdir()
        (root / ".git" / "hidden.md").write_text("hidden")

        with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
            client = TestClient(app)
            resp = client.get("/api/docs/tree")

    assert resp.status_code == 200
    data = resp.json()
    names = [f["name"] for f in data["files"]]
    assert "ok.md" in names
    assert "hidden.md" not in names


# ── docs file ────────────────────────────────────────────────────────────

def test_docs_file_returns_content():
    """File endpoint returns markdown content."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "hello.md").write_text("# Hello World")

        with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
            client = TestClient(app)
            resp = client.get(f"/api/docs/file?path={root / 'hello.md'}")

    assert resp.status_code == 200
    data = resp.json()
    assert data["content"] == "# Hello World"
    assert data["name"] == "hello.md"


def test_docs_file_path_traversal_blocked():
    """Path traversal outside docs roots returns 403."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        # Create a file OUTSIDE the docs root
        outside = Path(tempfile.gettempdir()) / "outside.md"
        outside.write_text("secret")
        try:
            with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
                client = TestClient(app)
                resp = client.get(f"/api/docs/file?path={outside}")
            assert resp.status_code == 403
        finally:
            outside.unlink(missing_ok=True)


def test_docs_file_not_found():
    """Non-existent file returns 404."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
            client = TestClient(app)
            resp = client.get(f"/api/docs/file?path={root / 'nonexistent.md'}")

    assert resp.status_code == 404


def test_docs_file_non_md_blocked():
    """Requesting a .py file is blocked even within the docs root."""
    _safe_cwd()
    from fastapi.testclient import TestClient
    import llamawatch.routes_framework as rf
    from llamawatch.server import app

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "script.py").write_text("import os")
        with mock.patch.object(rf, "_docs_all_roots", return_value=[(root, "Test")]):
            client = TestClient(app)
            resp = client.get(f"/api/docs/file?path={root / 'script.py'}")

    assert resp.status_code == 403
