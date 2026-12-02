"""
Custom middleware for the California Climate Model API.
"""

import time
import uuid
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from ..utils.logging import ClimateModelLogger
from ..utils.metrics import metrics as prom_metrics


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
                path=request.url.path,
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
                    "path": request.url.path,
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
                endpoint=request.url.path,
                status_code=status_code,
                duration=duration,
            )
