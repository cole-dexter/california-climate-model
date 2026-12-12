#!/bin/bash

# Deployment script for California Climate Model on Proxmox k3s

set -e
cd "$(dirname "${BASH_SOURCE[0]}")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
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

print_header() {
    echo -e "${BLUE}[STEP]${NC} $1"
}

# The local installers use the root-only K3s kubeconfig.
if [[ "${CCM_LOCAL_K3S:-0}" == 1 ]]; then
    kubectl() { sudo k3s kubectl "$@"; }
fi

# Check if kubectl is available
if ! command -v kubectl &> /dev/null; then
    print_error "kubectl is not installed or not in PATH"
    exit 1
fi

# Check if we can connect to cluster
if ! kubectl cluster-info &> /dev/null; then
    print_error "Cannot connect to k3s cluster"
    exit 1
fi

print_header "Starting deployment of California Climate Model on Proxmox k3s..."

# Get cluster info
print_status "Cluster information:"
kubectl cluster-info
echo ""

# Create namespace
print_header "Creating namespace..."
kubectl apply -f ../k8s/namespace.yaml

# Validate externally managed credentials before changing any workloads.
source ../k8s/check-secrets.sh
if ! require_climate_secrets; then
    if [[ "${CCM_LOCAL_K3S:-0}" == 1 && -t 0 ]]; then
        read -r -p "Provision the Secret in another terminal, then press Enter to retry. " _
        require_climate_secrets
    else
        exit 1
    fi
fi

# Deploy Longhorn storage
print_header "Deploying Longhorn distributed storage..."
kubectl apply -f storage/longhorn.yaml

# Wait for Longhorn to be ready
print_status "Waiting for Longhorn to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/longhorn-manager -n longhorn-system || {
    print_warning "Longhorn deployment timeout, continuing..."
}

# Deploy MetalLB
print_header "Deploying MetalLB load balancer..."
kubectl apply -f networking/metallb.yaml

# Wait for MetalLB to be ready
print_status "Waiting for MetalLB to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/metallb-controller -n metallb-system || {
    print_warning "MetalLB deployment timeout, continuing..."
}

# Create Proxmox-specific configmap
print_header "Creating Proxmox configuration..."
kubectl apply -f configmap-proxmox.yaml

# Deploy databases
print_header "Deploying databases..."
kubectl apply -f database-proxmox.yaml

# Wait for databases to be ready
print_status "Waiting for PostgreSQL to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/postgres -n climate-model || {
    print_warning "PostgreSQL deployment timeout, continuing..."
}

print_status "Waiting for Redis to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/redis -n climate-model || {
    print_warning "Redis deployment timeout, continuing..."
}

# Deploy Celery Beat
print_header "Deploying Celery Beat scheduler..."
kubectl apply -f ../k8s/beat.yaml

# Deploy workers
print_header "Deploying workers..."
kubectl apply -f workers-proxmox.yaml

# Deploy API
print_header "Deploying API server..."
kubectl apply -f api-proxmox.yaml

# Wait for API to be ready
print_status "Waiting for API to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/climate-api -n climate-model || {
    print_warning "API deployment timeout, continuing..."
}

# Deploy Flower
print_header "Deploying Flower monitoring..."
kubectl apply -f ../k8s/flower.yaml

# Deploy monitoring stack
print_header "Deploying monitoring stack..."
kubectl apply -f monitoring-proxmox.yaml

# Wait for monitoring to be ready
print_status "Waiting for monitoring stack to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/prometheus -n climate-model || {
    print_warning "Prometheus deployment timeout, continuing..."
}

kubectl wait --for=condition=available --timeout=300s deployment/grafana -n climate-model || {
    print_warning "Grafana deployment timeout, continuing..."
}

# Wait for all deployments to be ready
print_status "Waiting for all deployments to be ready..."
kubectl wait --for=condition=available --timeout=600s deployment --all -n climate-model || {
    print_warning "Some deployments may not be ready, continuing..."
}

# Get service information
print_header "Getting service information..."
kubectl get services -n climate-model

# Get pod information
print_header "Getting pod information..."
kubectl get pods -n climate-model

# Get storage information
print_header "Getting storage information..."
kubectl get pvc -n climate-model
kubectl get pv

print_status "Deployment completed!"

# Print access information
echo ""
print_header "Access Information:"
echo ""

# Get LoadBalancer IPs
API_IP=$(kubectl get service climate-api-service -n climate-model -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
GRAFANA_IP=$(kubectl get service grafana-service -n climate-model -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
PROMETHEUS_IP=$(kubectl get service prometheus-service -n climate-model -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")

if [ "$API_IP" != "pending" ] && [ -n "$API_IP" ]; then
    echo "  API Server: http://$API_IP:8000"
else
    echo "  API Server: kubectl port-forward svc/climate-api-service 8000:8000 -n climate-model"
fi

if [ "$GRAFANA_IP" != "pending" ] && [ -n "$GRAFANA_IP" ]; then
    echo "  Grafana: http://$GRAFANA_IP:3000"
else
    echo "  Grafana: kubectl port-forward svc/grafana-service 3000:3000 -n climate-model"
fi

if [ "$PROMETHEUS_IP" != "pending" ] && [ -n "$PROMETHEUS_IP" ]; then
    echo "  Prometheus: http://$PROMETHEUS_IP:9090"
else
    echo "  Prometheus: kubectl port-forward svc/prometheus-service 9090:9090 -n climate-model"
fi

echo "  Flower: kubectl port-forward svc/climate-flower-service 5555:5555 -n climate-model"
echo "  Longhorn UI: kubectl port-forward svc/longhorn-frontend 8080:80 -n longhorn-system"

echo ""
print_header "Health Checks:"
echo "  API Health: curl http://localhost:8000/health/"
echo "  Detailed Health: curl http://localhost:8000/health/detailed"

echo ""
print_header "Useful Commands:"
echo "  View logs: kubectl logs -f deployment/climate-api -n climate-model"
echo "  Scale workers: kubectl scale deployment climate-workers --replicas=3 -n climate-model"
echo "  Check storage: kubectl get pvc -n climate-model"
echo "  Monitor resources: kubectl top nodes && kubectl top pods -n climate-model"

echo ""
print_status "California Climate Model is now running on your Proxmox k3s cluster!"
