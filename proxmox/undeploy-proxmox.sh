#!/bin/bash

# Undeployment script for California Climate Model on Proxmox k3s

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

print_warning "This will delete all resources for the California Climate Model on Proxmox k3s!"
print_warning "This includes all persistent data (databases, monitoring data, etc.)"
read -p "Are you sure you want to continue? (y/N): " -n 1 -r
echo
if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    print_status "Undeployment cancelled"
    exit 0
fi

print_status "Starting undeployment of California Climate Model from Proxmox k3s..."

# Delete monitoring
print_status "Deleting monitoring stack..."
kubectl delete -f monitoring-proxmox.yaml --ignore-not-found=true

# Delete Flower
print_status "Deleting Flower monitoring..."
kubectl delete -f ../k8s/flower.yaml --ignore-not-found=true

# Delete API
print_status "Deleting API server..."
kubectl delete -f api-proxmox.yaml --ignore-not-found=true

# Delete workers
print_status "Deleting workers..."
kubectl delete -f workers-proxmox.yaml --ignore-not-found=true

# Delete Celery Beat
print_status "Deleting Celery Beat scheduler..."
kubectl delete -f ../k8s/beat.yaml --ignore-not-found=true

# Delete databases
print_status "Deleting databases..."
kubectl delete -f database-proxmox.yaml --ignore-not-found=true

# Delete configmap
print_status "Deleting Proxmox configuration..."
kubectl delete -f configmap-proxmox.yaml --ignore-not-found=true

# Delete MetalLB
print_status "Deleting MetalLB load balancer..."
kubectl delete -f networking/metallb.yaml --ignore-not-found=true

# Delete Longhorn
print_status "Deleting Longhorn storage..."
kubectl delete -f storage/longhorn.yaml --ignore-not-found=true

# Delete secrets
print_status "Deleting secrets..."
kubectl delete -f ../k8s/secrets.yaml --ignore-not-found=true

# Delete namespace (this will delete any remaining resources)
print_status "Deleting namespace..."
kubectl delete -f ../k8s/namespace.yaml --ignore-not-found=true

# Clean up any remaining PVCs
print_status "Cleaning up persistent volume claims..."
kubectl delete pvc --all -n climate-model --ignore-not-found=true

# Clean up any remaining PVs
print_status "Cleaning up persistent volumes..."
kubectl delete pv --all --ignore-not-found=true

print_status "Undeployment completed successfully!"
print_warning "Note: Longhorn data may still exist on nodes. Manual cleanup may be required."
