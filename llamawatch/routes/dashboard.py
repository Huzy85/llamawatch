"""Core dashboard read endpoints: widgets manifest, models, layout."""

import json

from fastapi import APIRouter, Request

from fastapi.responses import JSONResponse

from . import srv
from .. import security
from ..auth import is_auth_enabled
from ..config import get_config_dir
from ..layout import migrate_layout

router = APIRouter()


@router.get("/api/widgets")
async def get_widgets():
    """Return the manifest of all discovered collectors/widgets."""
    if srv._collector_registry is None:
        return []
    return srv._collector_registry.get_manifest()


_CTX_CACHE: dict[str, tuple[float, int | None]] = {}


def _auto_context_window(url: str, model_id: str) -> int | None:
    """Per-request context size a llama.cpp server reports in /props.

    Cached for five minutes. In router mode /props needs ?model=, and only a
    loaded model is ever named: naming an unloaded one makes the router load it.
    """
    import time
    import urllib.parse
    from llamawatch.collectors.token_usage import _http_get, _loaded_models
    if not url:
        return None
    key = f"{url}#{model_id}"
    hit = _CTX_CACHE.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    n = None
    for q in [""] + ([f"?model={urllib.parse.quote(model_id, safe='')}"]
                     if model_id and model_id in _loaded_models(url) else []):
        try:
            body = _http_get(f"{url.rstrip('/')}/props{q}")
            n = int(json.loads(body or "{}").get("default_generation_settings", {}).get("n_ctx") or 0) or None
        except Exception:
            n = None
        if n:
            break
    _CTX_CACHE[key] = (time.time(), n)
    return n


@router.get("/api/models")
async def get_models():
    """Return available models from the adapter registry."""
    if srv._adapters is None:
        return {"models": []}
    models = []
    for adapter in srv._adapters.get_all():
        name = adapter.config.get("name", "")
        health_status = "unknown"
        model_id = ""
        try:
            health_status = adapter.health()
            model_id = adapter.model_name()
        except Exception:
            pass
        models.append({
            "name": name,
            "model_id": model_id,
            "friendly_name": adapter.model_friendly_name() if model_id else name,
            "health": health_status,
            "url": adapter.url,
            # Explicit per-backend context window (tokens) for the chat meter.
            # None when unset → the chat shows a plain token count instead.
            "context_window": adapter.config.get("context_window")
                              or _auto_context_window(adapter.url, model_id),
        })
    return {"models": models}


@router.get("/api/layout")
async def get_layout():
    """Return the saved widget layout as a board structure, migrating legacy formats."""
    layout_path = get_config_dir() / "layout.json"
    if layout_path.exists():
        return migrate_layout(json.loads(layout_path.read_text()))
    return migrate_layout({"widgets": []})


_MAX_LAYOUT_BYTES = 256 * 1024


@router.post("/api/layout")
async def save_layout(request: Request):
    """Save the widget layout to the config directory."""
    if not security.action_allowed(request, is_auth_enabled()):
        return JSONResponse(status_code=403, content={"error": "not permitted from this client"})
    raw = await request.body()
    if len(raw) > _MAX_LAYOUT_BYTES:
        return JSONResponse(status_code=413, content={"error": "layout too large"})
    try:
        data = json.loads(raw)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "layout is not valid JSON"})
    if not isinstance(data, dict):
        return JSONResponse(status_code=400, content={"error": "layout must be a JSON object"})
    layout_path = get_config_dir() / "layout.json"
    layout_path.parent.mkdir(parents=True, exist_ok=True)
    layout_path.write_text(json.dumps(data, indent=2))
    return {"status": "ok"}
