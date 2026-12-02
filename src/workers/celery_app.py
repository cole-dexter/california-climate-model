"""
Celery application configuration for distributed homelab climate modeling.
"""

from celery import Celery
from kombu import Queue
from ..utils.config import config
from ..utils.logging import configure_logging

configure_logging()

celery_app = Celery(
    "climate_model",
    broker=config.celery_broker_url,
    backend=config.celery_result_backend,
    include=[
        "src.workers.climate_worker",
        "src.workers.fire_risk_worker",
        "src.workers.data_worker",
    ],
)

celery_app.conf.update(
    task_routes={
        "src.workers.climate_worker.*": {"queue": "climate"},
        "src.workers.fire_risk_worker.*": {"queue": "fire_risk"},
        "src.workers.data_worker.*": {"queue": "data"},
    },
    task_default_queue="default",
    task_queues=(
        Queue("default", routing_key="default"),
        Queue("climate", routing_key="climate"),
        Queue("fire_risk", routing_key="fire_risk"),
        Queue("data", routing_key="data"),
    ),
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_soft_time_limit=3600,
    task_time_limit=7200,
    result_expires=86400,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=1000,
    worker_send_task_events=True,
    task_send_sent_event=True,
    task_acks_late=True,
    worker_disable_rate_limits=False,
    worker_hijack_root_logger=False,
    worker_log_color=False,
)

# Periodic homelab observatory schedule
celery_app.conf.beat_schedule = {
    "hourly-live-noaa-ingestion": {
        "task": "src.workers.data_worker.ingest_live_noaa_observations",
        "schedule": 3600.0,  # Pull live NOAA METAR + update stateful FWI + alerts hourly
    },
    "daily-climate-update": {
        "task": "src.workers.climate_worker.update_daily_climate_data",
        "schedule": 86400.0,
    },
    "hourly-fire-risk-assessment": {
        "task": "src.workers.fire_risk_worker.assess_fire_risk_hourly",
        "schedule": 3600.0,
    },
}

celery_app.conf.timezone = "UTC"
