"""
Middleware for first-run detection, authentication enforcement, and security headers.
"""

from starlette.middleware.base import BaseHTTPMiddleware

ALLOWED_UNAUTHENTICATED_PATHS = {
    "/api/auth/setup",
    "/api/auth/login",
    "/api/auth/me",
    # Read by the login page, which is what an unset-up instance shows once
    # setup is done — and it answers the same before setup either way.
    "/api/auth/public-config",
}
# (The /api/auth/oidc/* endpoints need no entry: before setup there is no
# account a provider could sign anyone into.)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    # Tell browsers to only connect via HTTPS for the next year (ignored on HTTP)
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    # CSP: same-origin scripts/styles; inline styles allowed (Svelte); data: for QR SVGs
    # frame-src allows the OpenStreetMap embed; img-src allows Wikipedia thumbnails served locally
    # CartoDB tile servers and unpkg needed for the trip route map (Leaflet)
    # OpenFreeMap serves the planner map's vector tiles, style, glyphs and sprites;
    # MapLibre decodes them in a worker it starts from a blob: URL
    # thumb./upload.wikimedia.org: the planner's AI suggestions show a place's
    # Wikipedia thumbnail (suggestions/photos.py) — the API hands out thumb.
    # URLs today; image loads only, nothing is fetched by script
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https://*.basemaps.cartocdn.com https://*.tile.openstreetmap.org "
        "https://tiles.openfreemap.org https://thumb.wikimedia.org https://upload.wikimedia.org; "
        "connect-src 'self' https://*.basemaps.cartocdn.com https://*.tile.openstreetmap.org "
        "https://tiles.openfreemap.org; "
        "worker-src 'self' blob:; "
        "frame-src https://www.openstreetmap.org; "
        "frame-ancestors 'none';"
    ),
}


class FirstRunMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        # Block unauthenticated API access before setup is complete
        if request.url.path.startswith("/api/"):
            if request.url.path not in ALLOWED_UNAUTHENTICATED_PATHS:
                from .auth import has_any_users

                if not has_any_users():
                    from fastapi.responses import JSONResponse

                    sensitive = request.url.path.startswith(
                        ("/api/calendar-subscriptions", "/api/calendar-feeds/")
                    )
                    headers = {"Cache-Control": "no-store"} if sensitive else None
                    if request.url.path.startswith("/api/calendar-feeds/"):
                        headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
                    return JSONResponse(
                        {"detail": "Setup required", "setup_required": True},
                        status_code=503,
                        headers=headers,
                    )

        response = await call_next(request)

        # Add security headers to every response
        for header, value in _SECURITY_HEADERS.items():
            if header == "Referrer-Policy" and request.url.path.startswith("/api/calendar-feeds/"):
                response.headers[header] = "no-referrer"
            else:
                response.headers[header] = value

        if request.url.path == "/api/calendar-subscriptions" or request.url.path.startswith(
            "/api/calendar-subscriptions/"
        ):
            response.headers["Cache-Control"] = "no-store"

        if request.url.path.startswith("/api/calendar-feeds/") and response.status_code >= 400:
            response.headers["Cache-Control"] = "no-store"

        return response
