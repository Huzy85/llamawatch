"""Files tab: the search box also finds uploads in the inbox by filename."""

import os

from tests.test_security_patches import _client, app_env  # noqa: F401


def _inbox(app_env):
    d = app_env.dir / "inbox"
    (d / "llamawatch-share").mkdir(parents=True, exist_ok=True)
    return d


def test_empty_query_lists_nothing(app_env):
    d = _inbox(app_env)
    (d / "Recording 1.mp4").write_bytes(b"x")
    c, _ = _client(app_env)
    assert c.get("/api/files/inbox?q=").json() == {"files": []}


def test_finds_by_name_case_ignored_newest_first(app_env):
    d = _inbox(app_env)
    old = d / "Recording old.mp4"; old.write_bytes(b"a")
    new = d / "recording NEW.mp4"; new.write_bytes(b"bb")
    os.utime(old, (1000, 1000)); os.utime(new, (2000, 2000))
    (d / "notes.txt").write_text("n")
    (d / ".recording-hidden").write_text("h")
    (d / "recording-folder").mkdir()
    c, _ = _client(app_env)
    names = [f["name"] for f in c.get("/api/files/inbox?q=RECORDING").json()["files"]]
    assert names == ["recording NEW.mp4", "Recording old.mp4"]


def test_download_from_inbox(app_env):
    d = _inbox(app_env)
    (d / "clip.mp4").write_bytes(b"video")
    c, _ = _client(app_env)
    r = c.get("/api/files/download/clip.mp4?from=inbox")
    assert r.status_code == 200 and r.content == b"video"
    assert c.get("/api/files/download/clip.mp4").status_code == 404


def test_inbox_download_blocks_paths_and_hidden(app_env):
    d = _inbox(app_env)
    (d / ".secret").write_text("s")
    (app_env.dir / "outside.txt").write_text("o")
    c, _ = _client(app_env)
    assert c.get("/api/files/download/.secret?from=inbox").status_code == 404
    assert c.get("/api/files/download/..%2Foutside.txt?from=inbox").status_code == 404


def test_search_needs_login(app_env):
    from fastapi.testclient import TestClient
    from llamawatch.server import app
    r = TestClient(app).get("/api/files/inbox?q=a", follow_redirects=False)
    assert r.status_code in (401, 302, 303, 307)
