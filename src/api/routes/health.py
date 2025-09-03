"""
Health check endpoints for the climate model API.
"""

from fastapi import APIRouter, HTTPException
from datetime import datetime
from typing import Dict, Any
import psutil
import redis
from celery import Celery

from ...utils.config import config
from ...utils.logging import ClimateModelLogger
from ...workers.celery_app import celery_app

router = APIRouter()
logger = ClimateModelLogger("health")


@router.get("/")
async def health_check() -> Dict[str, Any]:
    """Basic health check endpoint."""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "service": "california-climate-model"
    }


@router.get("/detailed")
async def detailed_health_check() -> Dict[str, Any]:
    """Detailed health check with system metrics."""
    try:
        # System metrics
        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        # Redis connection check
        redis_status = "healthy"
        try:
            r = redis.from_url(config.redis_url)
            r.ping()
        except Exception as e:
            redis_status = f"unhealthy: {str(e)}"
        
        # Celery worker check
        celery_status = "healthy"
        try:
            inspect = celery_app.control.inspect()
            active_workers = inspect.active()
            if not active_workers:
                celery_status = "no active workers"
        except Exception as e:
            celery_status = f"unhealthy: {str(e)}"
        
        return {
            "status": "healthy",
            "timestamp": datetime.now().isoformat(),
            "service": "california-climate-model",
            "system": {
                "cpu_percent": cpu_percent,
                "memory_percent": memory.percent,
                "disk_percent": disk.percent,
                "available_memory_gb": memory.available / (1024**3),
                "available_disk_gb": disk.free / (1024**3)
            },
            "services": {
                "redis": redis_status,
                "celery": celery_status
            }
        }
        
    except Exception as e:
        logger.log_error(e, {"endpoint": "detailed_health_check"})
        raise HTTPException(status_code=500, detail=f"Health check failed: {str(e)}")


@router.get("/ready")
async def readiness_check() -> Dict[str, Any]:
    """Readiness check for Kubernetes."""
    try:
        # Check if all required services are available
        checks = {
            "redis": False,
            "celery": False
        }
        
        # Redis check
        try:
            r = redis.from_url(config.redis_url)
            r.ping()
            checks["redis"] = True
        except Exception:
            pass
        
        # Celery check
        try:
            inspect = celery_app.control.inspect()
            active_workers = inspect.active()
            checks["celery"] = len(active_workers) > 0
        except Exception:
            pass
        
        all_ready = all(checks.values())
        
        return {
            "ready": all_ready,
            "timestamp": datetime.now().isoformat(),
            "checks": checks
        }
        
    except Exception as e:
        logger.log_error(e, {"endpoint": "readiness_check"})
        return {
            "ready": False,
            "timestamp": datetime.now().isoformat(),
            "error": str(e)
        }


@router.get("/live")
async def liveness_check() -> Dict[str, Any]:
    """Liveness check for Kubernetes."""
    return {
        "alive": True,
        "timestamp": datetime.now().isoformat()
    }
