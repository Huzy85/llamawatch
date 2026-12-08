"""Single decision point for whether a dangerous (write) action is permitted."""
from .auth import validate_session  # re-exported so tests can monkeypatch here

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}

# Headers a reverse proxy or tunnel adds when it relays a request
# (nginx, Caddy, Traefik, Cloudflare Tunnel, Tailscale Funnel, ...). Their
# presence means the loopback source address belongs to the proxy, not to a
# genuine local client — so the localhost gate must NOT trust it. Without this,
# binding to 127.0.0.1 and exposing through a proxy would make every request
# look local and silently open the terminal/shell actions with auth off.
_PROXY_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
    "forwarded",
    "cf-connecting-ip",
    "true-client-ip",
)


def _is_proxied(request) -> bool:
    """True if the request carries any reverse-proxy/tunnel forwarding header."""
    headers = getattr(request, "headers", None)
    if not headers:
        return False
    for name in _PROXY_HEADERS:
        try:
            if headers.get(name):
                return True
        except Exception:
            pass
    return False


def is_local_request(request) -> bool:
    """True only for a genuine loopback client that did NOT arrive via a proxy.

    A reverse proxy or tunnel connects from 127.0.0.1, so ``client.host`` alone
    can't prove locality. If the request carries any forwarding header it was
    relayed — treat it as remote (fail closed). This is the gate that makes
    "no password = localhost only" actually hold behind a proxy.

    The Host header must also name this machine by a loopback name. A browser
    tricked by DNS rebinding connects to 127.0.0.1 but still asks for the
    attacker's own domain, so a foreign Host means the page that sent the
    request is not ours.
    """
    host = getattr(getattr(request, "client", None), "host", None)
    if host not in _LOCAL_HOSTS:
        return False
    if _is_proxied(request):
        return False
    return _host_header_is_local(request)


# ── CSRF defence-in-depth ─────────────────────────────────────────────────────
# The session cookie is SameSite=Lax, which already stops it being sent on a
# cross-site state-changing request — that's the primary CSRF defence. As a
# second layer, reject a cookie-authenticated write whose Origin/Referer clearly
# belongs to a different site. Proxy-safe: if the app sees a loopback Host (a
# reverse proxy rewrote it) we can't compare reliably, so we allow and lean on
# SameSite. Non-browser clients (no Origin/Referer) are not CSRF vectors → allowed.
import ipaddress as _ipaddress
from urllib.parse import urlparse as _urlparse


def _host_only(netloc: str) -> str:
    """Hostname from a netloc/authority: strip userinfo, port, IPv6 brackets."""
    netloc = (netloc or "").split("@")[-1]
    if netloc.startswith("["):
        return netloc[1:].split("]")[0]
    return netloc.split(":")[0]


def _port_of(netloc: str) -> str:
    """Port from a netloc/authority, or "" when none is written."""
    netloc = (netloc or "").split("@")[-1]
    if netloc.startswith("["):
        rest = netloc.split("]", 1)[-1]
        return rest[1:] if rest.startswith(":") else ""
    return netloc.split(":", 1)[1] if ":" in netloc else ""


def _is_loopback_host(host: str) -> bool:
    host = (host or "").rstrip(".").lower()
    if host in ("", "localhost") or host.endswith(".localhost"):
        return True
    try:
        ip = _ipaddress.ip_address(host)
    except ValueError:
        return False
    # 0.0.0.0 / :: is what a browser shows when the server binds every address
    # and the owner opens the printed URL on the machine itself.
    return ip.is_loopback or ip.is_unspecified


# Extra Host names accepted as "this machine". Empty in real use: the test
# suite adds the name its in-process client sends.
_EXTRA_LOCAL_HOST_NAMES: set[str] = set()


def _host_header_is_local(request) -> bool:
    """True when the Host header is absent or names a loopback address."""
    headers = getattr(request, "headers", None)
    if not headers:
        return True
    try:
        host = headers.get("host", "") or ""
    except Exception:
        return True
    name = _host_only(host)
    return name.lower() in _EXTRA_LOCAL_HOST_NAMES or _is_loopback_host(name)


def same_origin(request) -> bool:
    """True unless a browser page on another origin sent this request.

    Used when no password is set. Loopback alone is not proof the owner sent
    the request: any web page open in a browser on the same machine can reach
    127.0.0.1, open a WebSocket there or post a form. Browsers always say
    which page a WebSocket or a cross-origin write came from (Origin), so a
    request is accepted only when that origin is llamawatch's own address:
    same host AND same port. Clients that send no Origin, Referer or fetch
    metadata (curl, scripts, agents) are not browsers and pass.
    """
    headers = getattr(request, "headers", None)
    if not headers:
        return True
    try:
        if (headers.get("sec-fetch-site", "") or "").lower() == "cross-site":
            return False
        source = headers.get("origin", "") or headers.get("referer", "")
        host = headers.get("host", "") or ""
    except Exception:
        return False
    if not source:
        return True
    netloc = _urlparse(source).netloc
    if not netloc or not host:
        return False  # "null" origin (sandboxed page, file://) or no Host to match
    return (_host_only(netloc).lower() == _host_only(host).lower()
            and _port_of(netloc) == _port_of(host))


def csrf_ok(request) -> bool:
    """True unless the request is a clear cross-origin browser write."""
    headers = getattr(request, "headers", None)
    if not headers:
        return True
    source = headers.get("origin", "") or headers.get("referer", "")
    if not source:
        return True  # no browser origin → curl/API client, not a CSRF vector
    src = _urlparse(source).netloc
    src_host = _host_only(src).lower()
    host_header = headers.get("host", "") or ""
    host = _host_only(host_header).lower()
    if src_host == host:
        if host and _is_loopback_host(host):
            # Cookies ignore the port, so another app on this machine
            # (localhost:3000) shares our session cookie. The port tells us apart.
            return _port_of(src) == _port_of(host_header)
        return True
    forwarded = (headers.get("x-forwarded-host", "") or "").split(",")[0].strip()
    if forwarded and src_host == _host_only(forwarded).lower():
        return True  # the proxy told us the public name the browser used
    if _is_loopback_host(host):
        # A proxy rewrote Host to loopback, so the names can't be compared and
        # SameSite covers a foreign site. A loopback Origin is different: it is
        # another local app, same-site for cookies. Only a proxy's own headers
        # (which a web page cannot add) vouch for it.
        if _is_loopback_host(src_host):
            return _is_proxied(request)
        return True
    return False


# ── Approval replay ───────────────────────────────────────────────────────────
# When the owner approves a parked request, approvals.replay() re-sends it to
# the app in-process over raw ASGI. The replayed request carries a secret that
# exists only in this process's memory, so nothing on the network can forge it.
import hmac as _hmac
import secrets as _secrets

REPLAY_HEADER = "x-llamawatch-replay"
_REPLAY_SECRET = _secrets.token_hex(32)


def replay_secret() -> str:
    return _REPLAY_SECRET


def is_replay(request) -> bool:
    """True for a request replayed in-process by an approval (never from the network)."""
    headers = getattr(request, "headers", None)
    if not headers:
        return False
    try:
        given = headers.get(REPLAY_HEADER, "")
    except Exception:
        return False
    return bool(given) and _hmac.compare_digest(given, _REPLAY_SECRET)


def action_allowed(request, auth_enabled: bool) -> bool:
    if is_replay(request):
        return True
    if not auth_enabled:
        return is_local_request(request) and same_origin(request)
    token = request.cookies.get("lw_session", "")
    if not validate_session(token):
        return False
    return csrf_ok(request)


# ── Login rate limiting ───────────────────────────────────────────────────────
# Argon2 already makes each password check slow, but nothing caps the *rate* of
# attempts. A simple in-memory sliding-window limiter, keyed by client IP, stops
# an unbounded guessing flood. Buckets hold recent attempt timestamps per key.
import time as _time

_RATE_BUCKETS: dict[str, list[float]] = {}


def rate_limit(key: str, max_attempts: int, window_secs: float, now: float | None = None) -> bool:
    """Record an attempt for *key*; return True if allowed, False if over the limit.

    Sliding window: at most *max_attempts* within *window_secs*. A blocked attempt
    is NOT recorded, so the window drains and the key recovers. Pass *now* in tests
    to avoid real sleeps.
    """
    t = _time.monotonic() if now is None else now
    cutoff = t - window_secs
    bucket = [ts for ts in _RATE_BUCKETS.get(key, []) if ts > cutoff]
    if len(bucket) >= max_attempts:
        _RATE_BUCKETS[key] = bucket
        return False
    bucket.append(t)
    _RATE_BUCKETS[key] = bucket
    return True


def reset_rate_limits() -> None:
    """Clear all rate-limit buckets (test helper)."""
    _RATE_BUCKETS.clear()
