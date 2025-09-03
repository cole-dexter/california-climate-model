# California Climate Model Makefile

.PHONY: help install dev-install test lint format build run-api run-worker run-docker run-k8s clean

# Default target
help:
	@echo "California Climate Model - Available Commands:"
	@echo ""
	@echo "Development:"
	@echo "  install       Install production dependencies"
	@echo "  dev-install   Install development dependencies"
	@echo "  test          Run tests"
	@echo "  lint          Run linting checks"
	@echo "  format        Format code with black"
	@echo ""
	@echo "Building:"
	@echo "  build         Build Docker image"
	@echo ""
	@echo "Running:"
	@echo "  run-api       Run API server locally"
	@echo "  run-worker    Run Celery worker locally"
	@echo "  run-docker    Run with Docker Compose"
	@echo "  run-k8s       Deploy to Kubernetes"
	@echo ""
	@echo "Utilities:"
	@echo "  clean         Clean up temporary files"

# Installation
install:
	pip install -r requirements.txt

dev-install:
	pip install -r requirements.txt
	pip install pytest pytest-asyncio pytest-cov black flake8 mypy

# Testing
test:
	pytest tests/ -v --cov=src --cov-report=html --cov-report=term

lint:
	flake8 src/ tests/
	mypy src/

format:
	black src/ tests/

# Building
build:
	docker build -t california-climate-model:latest .

# Running locally
run-api:
	uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload

run-worker:
	celery -A src.workers.celery_app worker --loglevel=info

run-beat:
	celery -A src.workers.celery_app beat --loglevel=info

run-flower:
	celery -A src.workers.celery_app flower --port=5555

# Docker
run-docker:
	docker-compose up -d

run-docker-build:
	docker-compose up -d --build

stop-docker:
	docker-compose down

# Kubernetes
run-k8s:
	chmod +x k8s/deploy.sh
	./k8s/deploy.sh

stop-k8s:
	chmod +x k8s/undeploy.sh
	./k8s/undeploy.sh

# Utilities
clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf build/
	rm -rf dist/
	rm -rf .coverage
	rm -rf htmlcov/
	rm -rf .pytest_cache/

# Database
db-migrate:
	alembic upgrade head

db-revision:
	alembic revision --autogenerate -m "$(message)"

# Monitoring
logs:
	docker-compose logs -f

logs-api:
	docker-compose logs -f api

logs-worker:
	docker-compose logs -f climate-worker fire-risk-worker data-worker

# Health checks
health:
	curl -f http://localhost:8000/health/ || echo "API not responding"

health-detailed:
	curl -f http://localhost:8000/health/detailed || echo "API not responding"

# Quick start
quick-start: build run-docker
	@echo "California Climate Model is starting up..."
	@echo "API will be available at: http://localhost:8000"
	@echo "Flower monitoring at: http://localhost:5555"
	@echo "Grafana at: http://localhost:3000 (admin/admin)"
	@echo "Prometheus at: http://localhost:9090"
