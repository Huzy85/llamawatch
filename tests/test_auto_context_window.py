"""Chat context meter reads n_ctx from llama.cpp /props when none is configured."""
from llamawatch.collectors import token_usage
from llamawatch.routes import dashboard


def _fake(seen, loaded):
    def get(url, timeout=2.0):
        seen.append(url)
        if url.endswith("/v1/models"):
            st = "loaded" if loaded else "unloaded"
            return '{"data":[{"id":"m1","status":{"value":"%s"}}]}' % st
        if url.endswith("/props"):
            return None                      # router mode: bare /props refused
        if "props?model=m1" in url:
            return '{"default_generation_settings":{"n_ctx":65536}}'
        return None
    return get


def test_reads_loaded_model_context(monkeypatch):
    seen = []
    monkeypatch.setattr(token_usage, "_http_get", _fake(seen, True))
    dashboard._CTX_CACHE.clear()
    assert dashboard._auto_context_window("http://h:1", "m1") == 65536


def test_never_names_unloaded_model(monkeypatch):
    seen = []
    monkeypatch.setattr(token_usage, "_http_get", _fake(seen, False))
    dashboard._CTX_CACHE.clear()
    assert dashboard._auto_context_window("http://h:1", "m1") is None
    assert not any("?model=" in u for u in seen)
