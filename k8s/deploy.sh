#!/bin/bash

# Deployment script for California Climate Model on Kubernetes

set -e
cd "$(dirname "${BASH_SOURCE[0]}")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check if kubectl is available
if ! command -v kubectl &> /dev/null; then
    print_error "kubectl is not installed or not in PATH"
    exit 1
fi

# Check if we can connect to cluster
if ! kubectl cluster-info &> /dev/null; then
    print_error "Cannot connect to Kubernetes cluster"
    exit 1
fi

print_status "Starting deployment of California Climate Model..."

# Create namespace
print_status "Creating namespace..."
kubectl apply -f namespace.yaml

# Validate externally managed credentials before changing any workloads.
source ./check-secrets.sh
require_climate_secrets

# Create configmap
print_status "Creating configmap..."
kubectl apply -f configmap.yaml

# Deploy Redis
print_status "Deploying Redis..."
kubectl apply -f redis.yaml

# Wait for Redis to be ready
print_status "Waiting for Redis to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/redis -n climate-model

# Deploy PostgreSQL
print_status "Deploying PostgreSQL..."
kubectl apply -f postgres.yaml

# Wait for PostgreSQL to be ready
print_status "Waiting for PostgreSQL to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/postgres -n climate-model

# Deploy Celery Beat
print_status "Deploying Celery Beat scheduler..."
kubectl apply -f beat.yaml

# Deploy workers
print_status "Deploying workers..."
kubectl apply -f workers.yaml

# Deploy API
print_status "Deploying API server..."
kubectl apply -f api.yaml

# Wait for API to be ready
print_status "Waiting for API to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/climate-api -n climate-model

# Deploy Flower
print_status "Deploying Flower monitoring..."
kubectl apply -f flower.yaml

# Deploy monitoring
print_status "Deploying monitoring stack..."
kubectl apply -f monitoring.yaml

# Wait for all deployments to be ready
print_status "Waiting for all deployments to be ready..."
kubectl wait --for=condition=available --timeout=600s deployment --all -n climate-model

# Get service information
print_status "Getting service information..."
kubectl get services -n climate-model

# Get pod information
print_status "Getting pod information..."
kubectl get pods -n climate-model

print_status "Deployment completed successfully!"

# Print access information
echo ""
print_status "Access Information:"
echo "  API Server: kubectl port-forward svc/climate-api-service 8000:8000 -n climate-model"
echo "  Flower: kubectl port-forward svc/climate-flower-service 5555:5555 -n climate-model"
echo "  Prometheus: kubectl port-forward svc/prometheus-service 9090:9090 -n climate-model"
echo "  Grafana: kubectl port-forward svc/grafana-service 3000:3000 -n climate-model"
echo ""
print_status "To access the API:"
echo "  curl http://localhost:8000/health/"
echo ""
print_status "To access Flower:"
echo "  http://localhost:5555"
echo ""
print_status "To access Grafana:"
echo "  http://localhost:3000"
echo ""
print_status "To access Prometheus:"
echo "  http://localhost:9090"
