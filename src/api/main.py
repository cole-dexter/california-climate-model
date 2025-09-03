"""
Main FastAPI application for the California Climate Model.
"""

from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import uvicorn
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import asyncio

from ..utils.config import config
from ..utils.logging import configure_logging, ClimateModelLogger
from .routes import climate, fire_risk, health, tasks
from .middleware import LoggingMiddleware, MetricsMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    # Startup
    configure_logging()
    logger = ClimateModelLogger("api")
    logger.logger.info("Starting California Climate Model API")
    
    yield
    
    # Shutdown
    logger.logger.info("Shutting down California Climate Model API")


# Create FastAPI application
app = FastAPI(
    title="California Climate Model API",
    description="Distributed climate modeling system for California weather and wildfire risk assessment",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add custom middleware
app.add_middleware(LoggingMiddleware)
app.add_middleware(MetricsMiddleware)

# Include routers
app.include_router(health.router, prefix="/health", tags=["health"])
app.include_router(climate.router, prefix="/api/v1/climate", tags=["climate"])
app.include_router(fire_risk.router, prefix="/api/v1/fire-risk", tags=["fire-risk"])
app.include_router(tasks.router, prefix="/api/v1/tasks", tags=["tasks"])


@app.get("/")
async def root():
    """Root endpoint with API information."""
    return {
        "name": "California Climate Model API",
        "version": "1.0.0",
        "description": "Distributed climate modeling system for California weather and wildfire risk assessment",
        "endpoints": {
            "health": "/health",
            "climate": "/api/v1/climate",
            "fire_risk": "/api/v1/fire-risk",
            "tasks": "/api/v1/tasks",
            "docs": "/docs",
            "redoc": "/redoc"
        }
    }


@app.get("/api/v1/status")
async def get_status():
    """Get overall system status."""
    return {
        "status": "operational",
        "timestamp": datetime.now().isoformat(),
        "version": "1.0.0",
        "services": {
            "api": "operational",
            "climate_engine": "operational",
            "fire_risk_engine": "operational",
            "workers": "operational"
        }
    }


if __name__ == "__main__":
    uvicorn.run(
        "src.api.main:app",
        host=config.api_host,
        port=config.api_port,
        workers=config.api_workers,
        reload=True
    )
