"""
Custom middleware for the California Climate Model API.
"""

import time
import uuid
from typing import Callable
from fastapi import Request, Response
from starlette.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from ..utils.logging import ClimateModelLogger
from ..utils.config import config
from ..utils.metrics import metrics as prom_metrics


def _route(request):
    if config.home_server_mode:
        return getattr(request.scope.get("route"), "path", "unmatched")
    return request.url.path


class HomeOriginMiddleware(BaseHTTPMiddleware):
    """Block browser requests from other web sites to the local-only home profile."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site")
        if (origin is not None and origin != f"{request.url.scheme}://{request.headers.get('host')}") or (
            site is not None
            and site not in ("same-origin", "none")
            and (request.method != "GET" or request.headers.get("sec-fetch-mode") != "navigate")
        ):
            return JSONResponse({"detail": "Use the home server's own dashboard"}, status_code=403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware for structured request/response logging with request correlation IDs."""

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = ClimateModelLogger("api_middleware")

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = str(uuid.uuid4())
        start_time = time.perf_counter()

        try:
            response = await call_next(request)
            duration = time.perf_counter() - start_time

            self.logger.logger.info(
                "Request completed",
                request_id=request_id,
                method=request.method,
                path=_route(request),
                status_code=response.status_code,
                duration_seconds=round(duration, 4),
            )
            response.headers["X-Request-ID"] = request_id
            return response

        except Exception as exc:
            duration = time.perf_counter() - start_time
            self.logger.log_error(
                exc,
                {
                    "request_id": request_id,
                    "method": request.method,
                    "path": _route(request),
                    "duration_seconds": round(duration, 4),
                },
            )
            raise


class MetricsMiddleware(BaseHTTPMiddleware):
    """Middleware for recording API request counts and latency to Prometheus."""

    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start_time = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            duration = time.perf_counter() - start_time
            prom_metrics.record_api_request(
                method=request.method,
                endpoint=_route(request),
                status_code=status_code,
                duration=duration,
            )
