"""
Metrics endpoint for Prometheus monitoring.
"""

from fastapi import APIRouter, Response
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST

from ...utils.metrics import metrics

router = APIRouter()


@router.get("/")
async def get_metrics():
    """Get Prometheus metrics."""
    return Response(
        content=metrics.get_metrics(),
        media_type=CONTENT_TYPE_LATEST
    )
