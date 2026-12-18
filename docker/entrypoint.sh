#!/bin/bash

# Entrypoint script for California Climate Model containers

set -e

# Function to wait for services
wait_for_service() {
    local host=$1
    local port=$2
    local service_name=$3
    local max_attempts=30
    local attempt=1

    echo "Waiting for $service_name at $host:$port..."
    
    while [ $attempt -le $max_attempts ]; do
        if nc -z "$host" "$port"; then
            echo "$service_name is ready!"
            return 0
        fi
        
        echo "Attempt $attempt/$max_attempts: $service_name not ready, waiting 2 seconds..."
        sleep 2
        attempt=$((attempt + 1))
    done
    
    echo "ERROR: $service_name not available after $max_attempts attempts"
    exit 1
}

# Parse command line arguments
SERVICE_TYPE=${1:-api}

# A standalone API can serve local simulations without a broker. In a cluster
# the Redis service name is configured in its URL (e.g. redis-service on k8s).
if [[ -n ${REDIS_URL:-} || -n ${REDIS_HOST:-} || ${SERVICE_TYPE} != api ]]; then
    read -r host port < <(python - <<'PYTHON'
import os
from urllib.parse import urlsplit

url = urlsplit(os.environ.get("REDIS_URL") or os.environ.get("CELERY_BROKER_URL") or "redis://redis")
print(url.hostname or "redis", url.port or 6379)
PYTHON
    )
    wait_for_service "${REDIS_HOST:-$host}" "${REDIS_PORT:-$port}" "Redis"
fi

case $SERVICE_TYPE in
    "api")
        echo "Starting API server..."
        access=--access-log
        if [[ ${HOME_SERVER_MODE:-false} == true ]]; then
            access=--no-access-log
        fi
        
        # Start API server
        exec uvicorn src.api.main:app \
            --host 0.0.0.0 \
            --port 8000 \
            --workers ${API_WORKERS:-4} \
            "$access" \
            --log-level info
        ;;
    
    "worker")
        echo "Starting Celery worker..."
        
        # Start Celery worker
        exec celery -A src.workers.celery_app worker \
            --loglevel=info \
            --concurrency=${WORKER_CONCURRENCY:-4} \
            --queues=${WORKER_QUEUES:-default,climate,fire_risk,data} \
            --hostname=worker@%h
        ;;
    
    "beat")
        echo "Starting Celery beat scheduler..."
        
        # Start Celery beat
        exec celery -A src.workers.celery_app beat \
            --loglevel=info \
            --pidfile=/tmp/celerybeat.pid
        ;;
    
    "flower")
        echo "Starting Flower monitoring..."
        
        # Start Flower
        exec celery -A src.workers.celery_app flower --port=5555
        ;;
    
    *)
        echo "Unknown service type: $SERVICE_TYPE"
        echo "Available services: api, worker, beat, flower"
        exit 1
        ;;
esac
