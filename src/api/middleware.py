"""
Custom middleware for the climate model API.
"""

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp
import time
import uuid
from typing import Callable

from ..utils.logging import ClimateModelLogger
from ..utils.config import config


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware for request/response logging."""
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = ClimateModelLogger("api_middleware")
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Generate request ID
        request_id = str(uuid.uuid4())
        
        # Start time
        start_time = time.time()
        
        # Log request
        self.logger.logger.info(
            "Request started",
            request_id=request_id,
            method=request.method,
            url=str(request.url),
            client_ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent")
        )
        
        # Process request
        try:
            response = await call_next(request)
            
            # Calculate duration
            duration = time.time() - start_time
            
            # Log response
            self.logger.logger.info(
                "Request completed",
                request_id=request_id,
                status_code=response.status_code,
                duration_seconds=round(duration, 3)
            )
            
            # Add request ID to response headers
            response.headers["X-Request-ID"] = request_id
            
            return response
            
        except Exception as e:
            # Calculate duration
            duration = time.time() - start_time
            
            # Log error
            self.logger.log_error(e, {
                "request_id": request_id,
                "method": request.method,
                "url": str(request.url),
                "duration_seconds": round(duration, 3)
            })
            
            raise


class MetricsMiddleware(BaseHTTPMiddleware):
    """Middleware for collecting API metrics."""
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = ClimateModelLogger("metrics_middleware")
        
        # Simple in-memory metrics (in production, use Prometheus or similar)
        self.metrics = {
            "request_count": 0,
            "request_duration_total": 0.0,
            "error_count": 0,
            "endpoint_counts": {}
        }
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Start time
        start_time = time.time()
        
        # Increment request count
        self.metrics["request_count"] += 1
        
        # Track endpoint
        endpoint = f"{request.method} {request.url.path}"
        self.metrics["endpoint_counts"][endpoint] = self.metrics["endpoint_counts"].get(endpoint, 0) + 1
        
        # Process request
        try:
            response = await call_next(request)
            
            # Calculate duration
            duration = time.time() - start_time
            self.metrics["request_duration_total"] += duration
            
            return response
            
        except Exception as e:
            # Increment error count
            self.metrics["error_count"] += 1
            
            # Calculate duration
            duration = time.time() - start_time
            self.metrics["request_duration_total"] += duration
            
            raise
    
    def get_metrics(self) -> dict:
        """Get current metrics."""
        avg_duration = (
            self.metrics["request_duration_total"] / self.metrics["request_count"]
            if self.metrics["request_count"] > 0 else 0
        )
        
        return {
            "request_count": self.metrics["request_count"],
            "error_count": self.metrics["error_count"],
            "average_duration_seconds": round(avg_duration, 3),
            "endpoint_counts": self.metrics["endpoint_counts"]
        }
