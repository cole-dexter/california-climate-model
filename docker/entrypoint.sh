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
        if nc -z $host $port; then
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

case $SERVICE_TYPE in
    "api")
        echo "Starting API server..."
        
        # Wait for Redis
        wait_for_service ${REDIS_HOST:-redis} ${REDIS_PORT:-6379} "Redis"
        
        # Start API server
        exec uvicorn src.api.main:app \
            --host 0.0.0.0 \
            --port 8000 \
            --workers ${API_WORKERS:-4} \
            --access-log \
            --log-level info
        ;;
    
    "worker")
        echo "Starting Celery worker..."
        
        # Wait for Redis
        wait_for_service ${REDIS_HOST:-redis} ${REDIS_PORT:-6379} "Redis"
        
        # Start Celery worker
        exec celery -A src.workers.celery_app worker \
            --loglevel=info \
            --concurrency=${WORKER_CONCURRENCY:-4} \
            --queues=${WORKER_QUEUES:-default,climate,fire_risk,data} \
            --hostname=worker@%h
        ;;
    
    "beat")
        echo "Starting Celery beat scheduler..."
        
        # Wait for Redis
        wait_for_service ${REDIS_HOST:-redis} ${REDIS_PORT:-6379} "Redis"
        
        # Start Celery beat
        exec celery -A src.workers.celery_app beat \
            --loglevel=info \
            --pidfile=/tmp/celerybeat.pid
        ;;
    
    "flower")
        echo "Starting Flower monitoring..."
        
        # Wait for Redis
        wait_for_service ${REDIS_HOST:-redis} ${REDIS_PORT:-6379} "Redis"
        
        # Start Flower
        exec celery -A src.workers.celery_app flower \
            --port=5555 \
            --broker=${CELERY_BROKER_URL:-redis://redis:6379/0}
        ;;
    
    *)
        echo "Unknown service type: $SERVICE_TYPE"
        echo "Available services: api, worker, beat, flower"
        exit 1
        ;;
esac
