"""Protection for a server that others reach through a link: request limits and browser security headers."""

import hmac
import time
from collections import deque

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from . import config

_PROXY_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "forwarded")
_recent: dict[str, deque] = {}
MAX_TRACKED = 5000

# Styles are set from code all over the interface. Scripts come only from this server.
_POLICY = ("default-src 'self'; script-src 'self'{inline}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
           "media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")


def is_local(request: Request) -> bool:
    """The machine running the server, and not someone arriving through a tunnel or a proxy."""
    forwarded = any(h in request.headers for h in (*_PROXY_HEADERS, config.CLIENT_IP_HEADER))
    return not forwarded and bool(request.client) and request.client.host in {"127.0.0.1", "::1", "testclient"}


def is_owner(request: Request) -> bool:
    """The server's own machine, or whoever holds the admin key."""
    given = request.headers.get("x-admin-key", "")
    return is_local(request) or bool(config.ADMIN_KEY) and hmac.compare_digest(given.encode(), config.ADMIN_KEY.encode())


def _visitor(request: Request) -> str:
    # Only the configured header counts, since a visitor can send any other. In a list, the last address is the one
    # the nearest proxy saw, and earlier ones are whatever the visitor claimed.
    proxied = request.headers.get(config.CLIENT_IP_HEADER, "").split(",")[-1].strip()
    return (proxied or (request.client.host if request.client else "unknown"))[:64]


def over(key: str, most: int, window: int) -> int:
    """Seconds to wait when this key used up its share of the window, or 0 after counting this request."""
    now = time.monotonic()
    if len(_recent) > MAX_TRACKED:
        for old in [k for k, times in _recent.items() if not times or now - times[-1] > 3600]:
            del _recent[old]
    times = _recent.setdefault(key, deque())
    while times and now - times[0] > window:
        times.popleft()
    if len(times) >= most:
        return int(window - (now - times[0])) + 1
    times.append(now)
    return 0


async def protect(request: Request, call_next) -> Response:
    path = request.url.path
    if path.startswith(("/docs", "/redoc", "/openapi.json")) and not is_local(request):
        return JSONResponse({"detail": "Not Found"}, 404)
    if path.startswith("/api/") and not is_local(request):
        visitor = _visitor(request)
        after = over(f"all:{visitor}", config.REQUESTS_PER_MINUTE, 60)
        if not after and request.method == "POST" and path == "/api/calls":
            after = over(f"calls:{visitor}", config.CALLS_PER_HOUR, 3600)
        if after:
            return JSONResponse({"detail": "brain:limit"}, 429, {"Retry-After": str(after)})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    if not path.startswith(("/docs", "/redoc")):
        # The dashboard keeps its script inside the page
        response.headers["Content-Security-Policy"] = _POLICY.format(inline=" 'unsafe-inline'" if path == "/dashboard.html" else "")
    if not path.startswith("/api/"):
        # Checked again on every visit, so an update never mixes old and new files
        response.headers["Cache-Control"] = "no-cache"
    return response
