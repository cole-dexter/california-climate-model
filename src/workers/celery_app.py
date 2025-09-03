"""
Celery application configuration for distributed climate modeling.
"""

from celery import Celery
from kombu import Queue
from ..utils.config import config
from ..utils.logging import configure_logging

# Configure logging
configure_logging()

# Create Celery application
celery_app = Celery(
    'climate_model',
    broker=config.celery_broker_url,
    backend=config.celery_result_backend,
    include=[
        'src.workers.climate_worker',
        'src.workers.fire_risk_worker',
        'src.workers.data_worker'
    ]
)

# Celery configuration
celery_app.conf.update(
    # Task routing
    task_routes={
        'src.workers.climate_worker.*': {'queue': 'climate'},
        'src.workers.fire_risk_worker.*': {'queue': 'fire_risk'},
        'src.workers.data_worker.*': {'queue': 'data'},
    },
    
    # Queue configuration
    task_default_queue='default',
    task_queues=(
        Queue('default', routing_key='default'),
        Queue('climate', routing_key='climate'),
        Queue('fire_risk', routing_key='fire_risk'),
        Queue('data', routing_key='data'),
    ),
    
    # Task execution
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
    
    # Task time limits
    task_soft_time_limit=3600,  # 1 hour
    task_time_limit=7200,       # 2 hours
    
    # Result backend settings
    result_expires=86400,  # 24 hours
    
    # Worker settings
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=1000,
    
    # Monitoring
    worker_send_task_events=True,
    task_send_sent_event=True,
    
    # Retry settings
    task_acks_late=True,
    worker_disable_rate_limits=False,
    
    # Security
    worker_hijack_root_logger=False,
    worker_log_color=False,
)

# Optional: Configure periodic tasks
celery_app.conf.beat_schedule = {
    'daily-climate-update': {
        'task': 'src.workers.climate_worker.update_daily_climate_data',
        'schedule': 86400.0,  # Run daily
    },
    'hourly-fire-risk-assessment': {
        'task': 'src.workers.fire_risk_worker.assess_fire_risk_hourly',
        'schedule': 3600.0,  # Run hourly
    },
}

celery_app.conf.timezone = 'UTC'
