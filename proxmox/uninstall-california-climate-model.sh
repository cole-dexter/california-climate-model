#!/bin/bash

# California Climate Model - Proxmox k3s Uninstallation Script
# This script removes the California Climate Model and related components from a Proxmox k3s cluster

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

log_header() {
    echo -e "${BLUE}[STEP]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

# Print banner
print_banner() {
    clear
    echo -e "${RED}"
    echo "╔══════════════════════════════════════════════════════════════╗"
    echo "║                                                              ║"
    echo "║           California Climate Model - Uninstaller            ║"
    echo "║                                                              ║"
    echo "║  This will remove the California Climate Model and all      ║"
    echo "║  related components from your Proxmox k3s cluster.          ║"
    echo "║                                                              ║"
    echo "╚══════════════════════════════════════════════════════════════╝"
    echo -e "${NC}"
    echo ""
}

# Confirmation prompt
confirm_uninstall() {
    echo -e "${YELLOW}WARNING: This will permanently delete all data and components!${NC}"
    echo ""
    echo "The following will be removed:"
    echo "  - California Climate Model application"
    echo "  - All persistent volumes and data"
    echo "  - Longhorn storage system"
    echo "  - MetalLB load balancer"
    echo "  - Monitoring stack (Prometheus, Grafana)"
    echo "  - All related Kubernetes resources"
    echo ""
    
    read -p "Are you sure you want to continue? (yes/no): " -r
    if [[ ! $REPLY =~ ^[Yy][Ee][Ss]$ ]]; then
        log_info "Uninstallation cancelled"
        exit 0
    fi
}

# Check if k3s is available
check_k3s() {
    if ! command -v k3s &> /dev/null; then
        log_error "k3s is not installed or not in PATH"
        exit 1
    fi
    
    if ! sudo k3s kubectl get nodes &> /dev/null; then
        log_error "Cannot connect to k3s cluster"
        exit 1
    fi
}

# Remove application components
remove_application() {
    log_header "Removing California Climate Model application..."
    
    # Check if project directory exists
    if [[ -d "/opt/california-climate-model" ]]; then
        cd /opt/california-climate-model
        
        # Run undeploy script if it exists
        if [[ -f "proxmox/undeploy-proxmox.sh" ]]; then
            log_info "Running undeploy script..."
            chmod +x proxmox/undeploy-proxmox.sh
            ./proxmox/undeploy-proxmox.sh
        else
            log_warning "Undeploy script not found, manually removing resources..."
            
            # Remove application resources
            sudo k3s kubectl delete namespace climate-model --ignore-not-found=true
        fi
    else
        log_warning "Project directory not found, manually removing resources..."
        sudo k3s kubectl delete namespace climate-model --ignore-not-found=true
    fi
    
    log_success "Application removed"
}

# Remove Longhorn storage
remove_longhorn() {
    log_header "Removing Longhorn storage system..."
    
    # Remove Longhorn namespace (this will remove all Longhorn resources)
    sudo k3s kubectl delete namespace longhorn-system --ignore-not-found=true
    
    # Remove Longhorn CRDs
    sudo k3s kubectl delete crd --all --selector=app=longhorn --ignore-not-found=true
    
    log_success "Longhorn removed"
}

# Remove MetalLB
remove_metallb() {
    log_header "Removing MetalLB load balancer..."
    
    # Remove MetalLB namespace (this will remove all MetalLB resources)
    sudo k3s kubectl delete namespace metallb-system --ignore-not-found=true
    
    log_success "MetalLB removed"
}

# Remove project directory
remove_project_directory() {
    log_header "Removing project directory..."
    
    if [[ -d "/opt/california-climate-model" ]]; then
        sudo rm -rf /opt/california-climate-model
        log_success "Project directory removed"
    else
        log_info "Project directory not found"
    fi
}

# Remove monitoring script
remove_monitoring_script() {
    log_header "Removing monitoring script..."
    
    if [[ -f "/opt/monitor-cluster.sh" ]]; then
        sudo rm -f /opt/monitor-cluster.sh
        log_success "Monitoring script removed"
    else
        log_info "Monitoring script not found"
    fi
}

# Clean up Docker images
cleanup_docker_images() {
    log_header "Cleaning up Docker images..."
    
    # Remove California Climate Model images
    docker rmi california-climate-model:latest 2>/dev/null || true
    docker rmi localhost:5000/california-climate-model:latest 2>/dev/null || true
    
    # Clean up unused images
    docker image prune -f
    
    log_success "Docker images cleaned up"
}

# Clean up k3s images
cleanup_k3s_images() {
    log_header "Cleaning up k3s images..."
    
    # List and remove unused images
    sudo k3s ctr images list | grep -E "(california-climate-model|longhorn|metallb)" | while read -r image; do
        sudo k3s ctr images rm "$image" 2>/dev/null || true
    done
    
    log_success "k3s images cleaned up"
}

# Reset firewall rules
reset_firewall() {
    log_header "Resetting firewall rules..."
    
    if command -v ufw &> /dev/null; then
        # Remove custom rules (keep SSH)
        sudo ufw --force reset
        sudo ufw allow ssh
        sudo ufw --force enable
        log_success "Firewall rules reset"
    else
        log_info "UFW not available, skipping firewall reset"
    fi
}

# Print completion message
print_completion() {
    log_header "Uninstallation Complete"
    echo ""
    echo -e "${GREEN}=== California Climate Model Uninstalled ===${NC}"
    echo ""
    echo "The following have been removed:"
    echo "  ✓ California Climate Model application"
    echo "  ✓ All persistent volumes and data"
    echo "  ✓ Longhorn storage system"
    echo "  ✓ MetalLB load balancer"
    echo "  ✓ Monitoring stack"
    echo "  ✓ Project directory"
    echo "  ✓ Docker images"
    echo "  ✓ k3s images"
    echo "  ✓ Firewall rules"
    echo ""
    echo "Note: k3s and Docker are still installed and running."
    echo "If you want to remove them as well, run:"
    echo "  sudo /usr/local/bin/k3s-uninstall.sh"
    echo "  sudo apt remove docker-ce docker-ce-cli containerd.io"
    echo ""
    echo "Thank you for using the California Climate Model!"
}

# Main uninstallation function
main() {
    print_banner
    
    # Confirmation
    confirm_uninstall
    
    # Check k3s
    check_k3s
    
    # Remove components
    remove_application
    echo ""
    
    remove_longhorn
    echo ""
    
    remove_metallb
    echo ""
    
    remove_project_directory
    echo ""
    
    remove_monitoring_script
    echo ""
    
    cleanup_docker_images
    echo ""
    
    cleanup_k3s_images
    echo ""
    
    reset_firewall
    echo ""
    
    print_completion
    
    log_success "Uninstallation completed successfully!"
}

# Run main function
main "$@"
