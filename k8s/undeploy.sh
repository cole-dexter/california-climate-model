#!/bin/bash

# Undeployment script for California Climate Model on Kubernetes

set -e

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

print_warning "This will delete all resources for the California Climate Model!"
read -p "Are you sure you want to continue? (y/N): " -n 1 -r
echo
if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    print_status "Undeployment cancelled"
    exit 0
fi

print_status "Starting undeployment of California Climate Model..."

# Delete monitoring
print_status "Deleting monitoring stack..."
kubectl delete -f monitoring.yaml --ignore-not-found=true

# Delete Flower
print_status "Deleting Flower monitoring..."
kubectl delete -f flower.yaml --ignore-not-found=true

# Delete API
print_status "Deleting API server..."
kubectl delete -f api.yaml --ignore-not-found=true

# Delete workers
print_status "Deleting workers..."
kubectl delete -f workers.yaml --ignore-not-found=true

# Delete Celery Beat
print_status "Deleting Celery Beat scheduler..."
kubectl delete -f beat.yaml --ignore-not-found=true

# Delete PostgreSQL
print_status "Deleting PostgreSQL..."
kubectl delete -f postgres.yaml --ignore-not-found=true

# Delete Redis
print_status "Deleting Redis..."
kubectl delete -f redis.yaml --ignore-not-found=true

# Delete configmap
print_status "Deleting configmap..."
kubectl delete -f configmap.yaml --ignore-not-found=true

# Delete secrets
print_status "Deleting secrets..."
kubectl delete -f secrets.yaml --ignore-not-found=true

# Delete namespace (this will delete any remaining resources)
print_status "Deleting namespace..."
kubectl delete -f namespace.yaml --ignore-not-found=true

print_status "Undeployment completed successfully!"
