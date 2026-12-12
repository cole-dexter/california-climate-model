#!/bin/bash

# California Climate Model - Quick Setup Script
# This script provides a quick way to set up the California Climate Model on Proxmox k3s

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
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
    echo -e "${PURPLE}"
    echo "╔══════════════════════════════════════════════════════════════╗"
    echo "║                                                              ║"
    echo "║           California Climate Model - Quick Setup            ║"
    echo "║                                                              ║"
    echo "║  This script will help you quickly set up the California    ║"
    echo "║  Climate Model on your Proxmox k3s cluster.                 ║"
    echo "║                                                              ║"
    echo "╚══════════════════════════════════════════════════════════════╝"
    echo -e "${NC}"
    echo ""
}

# Check system requirements
check_requirements() {
    log_header "Checking system requirements..."
    
    # Check if running as root
    if [[ $EUID -eq 0 ]]; then
        log_error "This script should not be run as root"
        log_info "Please run as a regular user with sudo privileges"
        exit 1
    fi
    
    # Check available memory
    local mem_gb=$(free -g | awk '/^Mem:/{print $2}')
    if [[ $mem_gb -lt 4 ]]; then
        log_warning "System has less than 4GB RAM. Performance may be affected."
        echo "Continue anyway? (y/n)"
        read -r
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            exit 1
        fi
    else
        log_info "System has ${mem_gb}GB RAM"
    fi
    
    # Check available disk space
    local disk_gb=$(df -BG / | awk 'NR==2{print $4}' | sed 's/G//')
    if [[ $disk_gb -lt 20 ]]; then
        log_warning "System has less than 20GB free disk space"
        echo "Continue anyway? (y/n)"
        read -r
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            exit 1
        fi
    else
        log_info "System has ${disk_gb}GB free disk space"
    fi
    
    log_success "System requirements check completed"
}

# Show installation options
show_options() {
    log_header "Installation Options"
    echo ""
    echo "Choose an installation option:"
    echo ""
    echo "1. Full Installation (Recommended)"
    echo "   - Installs k3s and Docker. Requires separately managed Longhorn."
    echo "   - Clones project from GitHub"
    echo "   - Deploys complete application stack"
    echo "   - Sets up monitoring and firewall"
    echo ""
    echo "2. Quick Installation (k3s already installed)"
    echo "   - Assumes k3s and Docker are already installed"
    echo "   - Clones project and deploys application"
    echo "   - Skips system dependency installation"
    echo ""
    echo "3. Application Only (k3s and project ready)"
    echo "   - Assumes k3s, Docker, and project are ready"
    echo "   - Only deploys the application stack"
    echo "   - Fastest option for development"
    echo ""
    echo "4. Show system status"
    echo "   - Check what's already installed"
    echo "   - Show cluster status"
    echo ""
    echo "5. Exit"
    echo ""
}

# Check what's already installed
check_installed() {
    log_header "Checking installed components..."
    echo ""
    
    # Check Docker
    if command -v docker &> /dev/null; then
        log_success "Docker is installed"
        docker --version
    else
        log_warning "Docker is not installed"
    fi
    echo ""
    
    # Check k3s
    if command -v k3s &> /dev/null; then
        log_success "k3s is installed"
        k3s --version
        if sudo k3s kubectl get nodes &> /dev/null; then
            log_success "k3s cluster is running"
            sudo k3s kubectl get nodes
        else
            log_warning "k3s cluster is not running"
        fi
    else
        log_warning "k3s is not installed"
    fi
    echo ""
    
    # Check project directory
    if [[ -d "/opt/california-climate-model" ]]; then
        log_success "Project directory exists"
        ls -la /opt/california-climate-model/
    else
        log_warning "Project directory does not exist"
    fi
    echo ""
    
    # Check if application is deployed
    if sudo k3s kubectl get namespace climate-model &> /dev/null; then
        log_success "Application is deployed"
        sudo k3s kubectl get pods -n climate-model
    else
        log_warning "Application is not deployed"
    fi
    echo ""
}

# Run full installation
run_full_installation() {
    log_header "Running full installation..."
    
    if [[ -f "install-california-climate-model.sh" ]]; then
        chmod +x install-california-climate-model.sh
        ./install-california-climate-model.sh
    else
        log_error "Installation script not found"
        exit 1
    fi
}

# Run quick installation
run_quick_installation() {
    log_header "Running quick installation..."
    
    # Check if k3s is available
    if ! command -v k3s &> /dev/null; then
        log_error "k3s is not installed. Please run full installation first."
        exit 1
    fi
    
    if ! sudo k3s kubectl get nodes &> /dev/null; then
        log_error "k3s cluster is not running. Please start k3s first."
        exit 1
    fi
    
    # Clone project if not exists
    if [[ ! -d "/opt/california-climate-model" ]]; then
        log_info "Cloning project repository..."
        sudo git clone https://github.com/cole-dexter/california-climate-model.git /opt/california-climate-model
        sudo chown -R $USER:$USER /opt/california-climate-model
    fi
    
    # Navigate to project directory
    cd /opt/california-climate-model
    
    # Build Docker image
    log_info "Building Docker image..."
    source ./proxmox/application-image.sh
    build_local_image
    
    # Deploy application
    log_info "Deploying application..."
    chmod +x proxmox/deploy-proxmox.sh
    CCM_LOCAL_K3S=1 ./proxmox/deploy-proxmox.sh
    
    log_success "Quick installation completed"
}

# Run application only
run_application_only() {
    log_header "Running application deployment only..."
    
    # Check if project directory exists
    if [[ ! -d "/opt/california-climate-model" ]]; then
        log_error "Project directory not found. Please run quick installation first."
        exit 1
    fi
    
    # Navigate to project directory
    cd /opt/california-climate-model
    
    # Deploy application
    log_info "Deploying application..."
    chmod +x proxmox/deploy-proxmox.sh
    CCM_LOCAL_K3S=1 ./proxmox/deploy-proxmox.sh
    
    log_success "Application deployment completed"
}

# Show access information
show_access_info() {
    log_header "Access Information"
    echo ""
    
    local cluster_ip=$(hostname -I | awk '{print $1}')
    
    echo -e "${GREEN}=== California Climate Model Access ===${NC}"
    echo ""
    echo "Cluster IP: $cluster_ip"
    echo ""
    echo "API Server: http://$cluster_ip:8000"
    echo "Grafana: http://$cluster_ip:3000"
    echo "Prometheus: http://$cluster_ip:9090"
    echo "Flower: http://$cluster_ip:5555"
    echo "Longhorn UI: sudo k3s kubectl port-forward svc/longhorn-frontend 8080:80 -n longhorn-system"
    echo ""
    echo "Health Check: curl http://$cluster_ip:8000/health/"
    echo ""
}

# Main function
main() {
    print_banner
    
    while true; do
        show_options
        read -p "Enter your choice (1-5): " choice
        
        case $choice in
            1)
                check_requirements
                run_full_installation
                show_access_info
                break
                ;;
            2)
                run_quick_installation
                show_access_info
                break
                ;;
            3)
                run_application_only
                show_access_info
                break
                ;;
            4)
                check_installed
                ;;
            5)
                log_info "Exiting..."
                exit 0
                ;;
            *)
                log_error "Invalid choice. Please enter 1-5."
                ;;
        esac
        
        echo ""
        read -p "Press Enter to continue..."
        clear
    done
}

# Run main function
main "$@"
