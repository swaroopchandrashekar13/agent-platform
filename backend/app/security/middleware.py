"""HTTP security middleware: security headers, request size limit and rate limiting."""

from __future__ import annotations

import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.security.audit import client_ip

MAX_BODY_BYTES = 2_000_000
AUTH_PATHS = ("/api/auth/login", "/api/auth/register", "/api/auth/refresh")

# The API only ever returns JSON, so it can use the strictest policy.
API_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}
# FastAPI's /docs page loads Swagger UI from a CDN and runs inline script.
DOCS_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: "
    "https://fastapi.tiangolo.com; frame-ancestors 'none'"
)


def _rate_key(request: Request) -> tuple[str, int]:
    settings = get_settings()
    ip = client_ip(request) or "unknown"
    path = request.url.path
    if path in AUTH_PATHS:
        return f"auth:{ip}", settings.auth_rate_limit_per_minute
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            return f"user:{decode_access_token(auth[7:])['sub']}", settings.rate_limit_per_minute
        except (jwt.PyJWTError, KeyError):
            pass
    return f"ip:{ip}", settings.rate_limit_per_minute


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def security(request: Request, call_next):
        settings = get_settings()
        path = request.url.path
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
        if (
            settings.rate_limit_enabled
            and path.startswith("/api/")
            and not path.startswith("/api/health")
        ):
            key, limit = _rate_key(request)
            allowed, retry_after = request.app.state.limiter.hit(key, limit)
            if not allowed:
                return JSONResponse(
                    {"detail": "Too many requests. Slow down and try again shortly."},
                    status_code=429,
                    headers={"Retry-After": str(retry_after), **API_HEADERS},
                )
        response = await call_next(request)
        for name, value in API_HEADERS.items():
            response.headers.setdefault(name, value)
        if path in ("/docs", "/redoc"):
            response.headers["Content-Security-Policy"] = DOCS_CSP
            del response.headers["Cache-Control"]
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response
