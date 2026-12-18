"""
Main FastAPI application for the California Climate Model.
"""

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Any
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import __version__
from ..utils.config import config
from ..utils.logging import configure_logging, ClimateModelLogger
from ..db.database import init_db
from .routes import climate, fire_risk, health, history, landscape, live, metrics, monitors, tasks
from .routes import environment, hazards, validation, terrain, field_observations, hazard_evidence
from .routes import local
from ..fire_risk import occurrence, severity
from .middleware import HomeOriginMiddleware, LoggingMiddleware, MetricsMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    configure_logging()
    init_db()
    logger = ClimateModelLogger("api")
    logger.logger.info("Starting California Climate Model API", version=__version__)
    yield
    logger.logger.info("Shutting down California Climate Model API")


app = FastAPI(
    title="California Climate Model API",
    description=(
        "Homelab-ready, physics-based California climate observatory, live NOAA/NIFC/USGS "
        "data ingestion, Canadian FWI wildfire risk engine, and 2D Rothermel + Monte Carlo "
        "fire spread modeling platform."
    ),
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[] if config.home_server_mode else config.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(LoggingMiddleware)
app.add_middleware(MetricsMiddleware)
if config.home_server_mode:
    app.add_middleware(HomeOriginMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.home_allowed_hosts, www_redirect=False)

# Mount routers
app.include_router(hazard_evidence.router, prefix="/api/v1", tags=["hazard-evidence"])
app.include_router(terrain.router, prefix="/api/v1/terrain", tags=["terrain"])
app.include_router(field_observations.router, prefix="/api/v1", tags=["field-observations"])
app.include_router(validation.router, prefix="/api/v1", tags=["validation"])
app.include_router(occurrence.router, prefix="/api/v1", tags=["fire-discovery"])
app.include_router(severity.router, prefix="/api/v1", tags=["final-size"])
app.include_router(hazards.router, prefix="/api/v1", tags=["multi-hazard"])
app.include_router(environment.router, prefix="/api/v1", tags=["environment"])

app.include_router(health.router, prefix="/health", tags=["health"])
app.include_router(metrics.router, prefix="/metrics", tags=["metrics"])
app.include_router(climate.router, prefix="/api/v1/climate", tags=["climate"])
app.include_router(fire_risk.router, prefix="/api/v1/fire-risk", tags=["fire-risk"])
app.include_router(live.router, prefix="/api/v1/live", tags=["live-feeds"])
app.include_router(monitors.router, prefix="/api/v1/monitors", tags=["monitored-addresses"])
app.include_router(local.router, prefix="/api/v1/local", tags=["local-outlook"])
app.include_router(history.router, prefix="/api/v1/history", tags=["climate-history"])
app.include_router(landscape.router, prefix="/api/v1/landscape", tags=["landscape"])
app.include_router(tasks.router, prefix="/api/v1/tasks", tags=["tasks"])


@app.get("/")
async def root() -> Dict[str, Any]:
    """Root endpoint with API directory."""
    return {
        "name": "California Climate Model API",
        "version": __version__,
        "description": "Homelab California climate observatory, live feeds & wildfire behavior API",
        "endpoints": {
            "dashboard": "/dashboard",
            "health": "/health",
            "metrics": "/metrics",
            "climate": "/api/v1/climate",
            "occurrence": "/api/v1/occurrence/summary",
            "severity": "/api/v1/severity/summary",
            "validation": "/api/v1/validation/report-timing",
            "environment": "/api/v1/environment/nearby",
            "hazards": "/api/v1/hazards/outlook",
            "fire_risk": "/api/v1/fire-risk",
            "live": "/api/v1/live",
            "history": "/api/v1/history",
            "landscape": "/api/v1/landscape",
            "tasks": "/api/v1/tasks",
            "docs": "/docs",
            "redoc": "/redoc",
        },
    }


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_FRONTEND_DIST / "assets").exists():
    app.mount("/dashboard/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="dashboard-assets")


@app.get("/dashboard", response_class=HTMLResponse, tags=["dashboard"])
@app.get("/dashboard/", response_class=HTMLResponse, tags=["dashboard"])
async def dashboard() -> HTMLResponse:
    """Serve the interactive React + shadcn/ui + MapLibre GL JS Observatory dashboard."""
    spa_index = _FRONTEND_DIST / "index.html"
    if spa_index.exists():
        return HTMLResponse(content=spa_index.read_text(encoding="utf-8"))
    html_path = Path(__file__).resolve().parent / "static" / "dashboard.html"
    if html_path.exists():
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>California Climate Model</h1><p>Visit <a href='/docs'>/docs</a>.</p>")


@app.get("/api/v1/status")
async def get_status() -> Dict[str, Any]:
    """Get overall system status."""
    try:
        import _ca_climate_core  # type: ignore[import-not-found]
        kernel_info = dict(_ca_climate_core.core_info())
    except ImportError:
        kernel_info = {"engine": "python_fallback", "version": "pure-python", "rayon_threads": 1}

    return {
        "status": "operational",
        "timestamp": datetime.now().isoformat(),
        "version": __version__,
        "physics_kernel": kernel_info,
        "services": {
            "api": "operational",
            "climate_engine": "operational",
            "fire_risk_engine": "operational",
            "rothermel_spread": "operational",
            "metrics": "operational",
        },
    }


def main() -> None:
    """CLI entry point for running the API server."""
    uvicorn.run(
        "src.api.main:app",
        host=config.api_host,
        port=config.api_port,
        workers=config.api_workers,
    )


if __name__ == "__main__":
    main()
