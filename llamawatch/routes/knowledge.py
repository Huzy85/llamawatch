"""Knowledge endpoints: anomaly explain, web search and file transfer."""

import asyncio
import json
import os
from pathlib import Path
import urllib.request

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from . import srv
from .. import approvals, audit, security
from ..auth import is_auth_enabled
from ..config import load_config
from ..collectors import anomaly as _anomaly_mod

router = APIRouter()


# ── Anomaly LLM Explain API ────────────────────────────────────────────

@router.post("/api/anomaly/explain")
async def anomaly_explain(request: Request):
    """Send anomaly context to the local LLM for a root cause one-liner."""
    body = await request.json()
    anomalies_list = body.get("anomalies", [])
    if not anomalies_list:
        return {"explanation": "No anomalies to explain"}

    prompt = _anomaly_mod.build_llm_prompt(anomalies_list)

    if srv._adapters is None:
        return JSONResponse(status_code=503, content={"error": "No backends configured"})
    adapter = srv._adapters.get_primary()
    if adapter is None:
        return JSONResponse(status_code=503, content={"error": "No backend available"})

    url = adapter.chat_completions_url()
    model_id = adapter.model_name()

    def _ask():
        messages = [
            {"role": "system", "content": "You are a concise ops assistant. Answer in one sentence."},
            {"role": "user", "content": prompt},
        ]
        payload = json.dumps({"model": model_id, "messages": messages, "max_tokens": 150}).encode()
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        resp = urllib.request.urlopen(req, timeout=15)
        data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()

    try:
        loop = asyncio.get_running_loop()
        explanation = await loop.run_in_executor(None, _ask)
        return {"explanation": explanation}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@router.post("/api/search")
async def web_search(q: str = Query(...)):
    """Search via a configured SearXNG instance and return results."""
    base = load_config().get("searxng_url")
    if not base:
        return {"results": [], "disabled": True}

    def _do_search():
        try:
            url = f"{base.rstrip('/')}/search?q={urllib.request.quote(q)}&format=json"
            req = urllib.request.Request(url)
            resp = urllib.request.urlopen(req, timeout=10)
            data = json.loads(resp.read().decode())
            results = []
            for r in (data.get("results") or [])[:5]:
                results.append({
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": r.get("content", ""),
                })
            # Direct answers / infoboxes (conversions, facts, sometimes weather)
            answers = [a for a in (data.get("answers") or []) if a]
            infoboxes = []
            for ib in (data.get("infoboxes") or [])[:2]:
                txt = ib.get("content") or ""
                if txt:
                    infoboxes.append(txt)
            return {"results": results, "answers": answers, "infoboxes": infoboxes}
        except Exception as e:
            return {"error": str(e), "results": []}

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _do_search)


@router.post("/api/search/refine-query")
async def refine_search_query(request: Request):
    """Use the primary LLM to convert a user message into a better search query."""
    body = await request.json()
    message = (body.get("message") or "").strip()
    history = body.get("history") or []  # recent [{role, content}] pairs for context
    if not message:
        return {"query": message}

    adapter = srv._adapters.get_primary() if srv._adapters else None
    if adapter is None:
        return {"query": message}

    def _call_llm():
        try:
            url = adapter.chat_completions_url()
            model_id = adapter.model_name()
            # Build context summary from recent history (last 4 turns, user messages only)
            context_turns = [m for m in history[-8:] if m.get("role") in ("user", "assistant")]
            if context_turns:
                ctx_text = "\n".join(
                    f"{m['role'].capitalize()}: {str(m.get('content',''))[:200]}"
                    for m in context_turns
                )
                user_content = f"Conversation so far:\n{ctx_text}\n\nNew message: {message}"
            else:
                user_content = message
            payload = {
                "model": model_id,
                "stream": False,
                "max_tokens": 30,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [
                    {"role": "system", "content": "Given the conversation context, convert the latest user message into a short, effective web search query (3-7 words). Reply with only the search query, nothing else. No quotes, no punctuation at the end."},
                    {"role": "user", "content": user_content},
                ],
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            resp = urllib.request.urlopen(req, timeout=8)
            data = json.loads(resp.read().decode())
            query = data["choices"][0]["message"]["content"]
            # Strip Qwen3 thinking block if present
            if "</think>" in query:
                query = query[query.rfind("</think>") + 8:]
            query = query.strip().strip('"').strip("'")
            return query if query else message
        except Exception:
            return message

    loop = asyncio.get_running_loop()
    query = await loop.run_in_executor(None, _call_llm)
    return {"query": query}


# ── File transfer (upload to inbox, download from share) ──────────────────────

def _inbox_dir() -> Path:
    p = load_config().get("inbox_path", "~/inbox")
    return Path(os.path.expanduser(p))


def _share_dir() -> Path:
    p = load_config().get("share_path")
    if p:
        return Path(os.path.expanduser(p))
    return _inbox_dir() / "llamawatch-share"


_MAX_UPLOAD_MB = 1024


@router.post("/api/files/upload")
async def files_upload(request: Request):
    """Accept multipart file upload and save to ~/inbox/.

    The body is checked against the size limit before it is parsed, files are
    copied in chunks (never whole into memory), and an existing file is never
    overwritten: the new one gets a " (1)" style suffix.
    """
    import aiofiles
    if not security.action_allowed(request, is_auth_enabled()):
        return JSONResponse(status_code=403, content={"error": "not permitted from this client"})
    limit = _MAX_UPLOAD_MB * 1024 * 1024
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    if declared > limit:
        return JSONResponse(status_code=413, content={"error": f"upload exceeds {_MAX_UPLOAD_MB}MB limit"})
    form = await request.form()
    saved = []
    errors = []
    inbox = _inbox_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    for field_name, field in form.multi_items():
        if not hasattr(field, "filename") or not field.filename:
            continue
        # Sanitise filename — strip path components
        safe_name = Path(field.filename).name
        if not safe_name or safe_name in (".", ".."):
            continue
        dest = _unique_path(inbox / safe_name)
        try:
            written = 0
            async with aiofiles.open(dest, "xb") as f:
                while chunk := await field.read(1024 * 1024):
                    written += len(chunk)
                    if written > limit:
                        break
                    await f.write(chunk)
            if written > limit:
                dest.unlink(missing_ok=True)
                errors.append(f"{safe_name}: exceeds {_MAX_UPLOAD_MB}MB limit")
                continue
            saved.append(dest.name)
        except Exception as e:
            errors.append(f"{safe_name}: {e}")
    if saved:
        audit.append("file_upload", ",".join(saved)[:300], actor=approvals.actor(request))
    return {"saved": saved, "errors": errors}


def _unique_path(path: Path) -> Path:
    """`path`, or `name (n).ext` when that name is already taken."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for n in range(1, 1000):
        candidate = path.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
    raise OSError("too many files with this name")


@router.get("/api/files/list")
async def files_list():
    """List files in the share directory available for download."""
    share = _share_dir()
    share.mkdir(parents=True, exist_ok=True)
    files = []
    for p in sorted(share.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file():
            st = p.stat()
            files.append({
                "name": p.name,
                "size": st.st_size,
                "modified": int(st.st_mtime),
            })
    return {"files": files}


@router.get("/api/files/inbox")
async def files_inbox_search(q: str = Query("", max_length=200), limit: int = Query(100, ge=1, le=500)):
    """Find files directly inside the inbox whose name contains q (case ignored).

    Top level only, no subfolders, newest first. An empty q returns nothing:
    the inbox holds thousands of files, so it is searched, never listed whole.
    """
    needle = q.strip().lower()
    if not needle:
        return {"files": []}
    inbox = _inbox_dir()
    if not inbox.is_dir():
        return {"files": []}
    found = []
    for p in inbox.iterdir():
        if p.name.startswith(".") or needle not in p.name.lower():
            continue
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue
        found.append({"name": p.name, "size": st.st_size, "modified": int(st.st_mtime)})
    found.sort(key=lambda f: f["modified"], reverse=True)
    return {"files": found[:limit]}


@router.get("/api/files/download/{filename}")
async def files_download(filename: str, source: str = Query("share", alias="from")):
    """Serve a file from the share directory (or, with ?from=inbox, the inbox) for download."""
    safe = Path(filename).name
    if safe.startswith(".") and source == "inbox":
        return JSONResponse({"error": "not found"}, status_code=404)
    path = (_inbox_dir() if source == "inbox" else _share_dir()) / safe
    if not path.exists() or not path.is_file():
        return JSONResponse({"error": "not found"}, status_code=404)
    return FileResponse(str(path), filename=safe, media_type="application/octet-stream")


@router.delete("/api/files/share/{filename}")
async def files_delete(filename: str, request: Request):
    """Delete a file from the share directory."""
    if not security.action_allowed(request, is_auth_enabled()):
        return JSONResponse({"error": "not permitted"}, status_code=403)
    safe = Path(filename).name
    path = _share_dir() / safe
    if not path.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    path.unlink()
    return {"deleted": safe}
