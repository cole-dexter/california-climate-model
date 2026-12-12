#!/bin/bash

# California Climate Model - Proxmox k3s Installation Script
# This script automates the deployment of the California Climate Model on a Proxmox k3s cluster
# Similar to tteck Proxmox helper scripts

set -e

# Script configuration
SCRIPT_VERSION="1.0.0"
SCRIPT_NAME="California Climate Model Installer"
GITHUB_REPO="https://github.com/coled/california-climate-model.git"
K3S_VERSION="v1.28.5+k3s1"
LONGHORN_VERSION="v1.5.3"
METALLB_VERSION="v0.13.12"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
CYAN='\033[0;36m'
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

log_debug() {
    echo -e "${CYAN}[DEBUG]${NC} $1"
}

# Print banner
print_banner() {
    clear
    echo -e "${PURPLE}"
    echo "╔══════════════════════════════════════════════════════════════╗"
    echo "║                                                              ║"
    echo "║           California Climate Model - Proxmox k3s            ║"
    echo "║                    Installation Script                       ║"
    echo "║                                                              ║"
    echo "║  Version: $SCRIPT_VERSION                                           ║"
    echo "║  Author:  AI Assistant                                       ║"
    echo "║                                                              ║"
    echo "╚══════════════════════════════════════════════════════════════╝"
    echo -e "${NC}"
    echo ""
}

# Check if running as root
check_root() {
    if [[ $EUID -eq 0 ]]; then
        log_error "This script should not be run as root"
        log_info "Please run as a regular user with sudo privileges"
        exit 1
    fi
}

# Check system requirements
check_requirements() {
    log_header "Checking system requirements..."
    
    # Check OS
    if [[ ! -f /etc/os-release ]]; then
        log_error "Cannot determine OS version"
        exit 1
    fi
    
    source /etc/os-release
    log_info "Detected OS: $NAME $VERSION"
    
    # Check if it's a supported OS
    if [[ "$ID" != "debian" && "$ID" != "ubuntu" ]]; then
        log_warning "This script is designed for Debian/Ubuntu systems"
        log_warning "Proceeding anyway, but some features may not work"
    fi
    
    # Check available memory
    local mem_gb=$(free -g | awk '/^Mem:/{print $2}')
    if [[ $mem_gb -lt 4 ]]; then
        log_warning "System has less than 4GB RAM. Performance may be affected."
    else
        log_info "System has ${mem_gb}GB RAM"
    fi
    
    # Check available disk space
    local disk_gb=$(df -BG / | awk 'NR==2{print $4}' | sed 's/G//')
    if [[ $disk_gb -lt 20 ]]; then
        log_warning "System has less than 20GB free disk space"
    else
        log_info "System has ${disk_gb}GB free disk space"
    fi
    
    # Check if running in Proxmox
    if [[ -f /etc/pve/.version ]]; then
        log_info "Detected Proxmox VE environment"
    else
        log_warning "Not running in Proxmox VE. Some optimizations may not apply."
    fi
}

# Install system dependencies
install_dependencies() {
    log_header "Installing system dependencies..."
    
    # Update package list
    log_info "Updating package list..."
    sudo apt update
    
    # Install required packages
    local packages=(
        "curl"
        "wget"
        "git"
        "jq"
        "htop"
        "vim"
        "unzip"
        "software-properties-common"
        "apt-transport-https"
        "ca-certificates"
        "gnupg"
        "lsb-release"
    )
    
    log_info "Installing packages: ${packages[*]}"
    sudo apt install -y "${packages[@]}"
    
    log_success "System dependencies installed"
}

# Install Docker
install_docker() {
    log_header "Installing Docker..."
    
    # Check if Docker is already installed
    if command -v docker &> /dev/null; then
        log_info "Docker is already installed"
        return
    fi
    
    # Add Docker's official GPG key
    log_info "Adding Docker GPG key..."
    sudo mkdir -p /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    
    # Add Docker repository
    log_info "Adding Docker repository..."
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
    
    # Update package list
    sudo apt update
    
    # Install Docker
    log_info "Installing Docker..."
    sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    
    # Add current user to docker group
    log_info "Adding user to docker group..."
    sudo usermod -aG docker $USER
    
    # Start and enable Docker
    sudo systemctl start docker
    sudo systemctl enable docker
    
    log_success "Docker installed successfully"
}

# Install k3s
install_k3s() {
    log_header "Installing k3s..."
    
    # Check if k3s is already installed
    if command -v k3s &> /dev/null; then
        log_info "k3s is already installed"
        return
    fi
    
    # Install k3s
    log_info "Installing k3s version $K3S_VERSION..."
    curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$K3S_VERSION" sh -s - \
        --disable traefik \
        --disable servicelb \
        --disable local-storage \
        --write-kubeconfig-mode 600
    
    # Wait for k3s to be ready
    log_info "Waiting for k3s to be ready..."
    local max_attempts=30
    local attempt=1
    
    while [[ $attempt -le $max_attempts ]]; do
        if sudo k3s kubectl get nodes &> /dev/null; then
            log_success "k3s is ready"
            break
        fi
        
        log_info "Waiting for k3s... (attempt $attempt/$max_attempts)"
        sleep 10
        ((attempt++))
    done
    
    if [[ $attempt -gt $max_attempts ]]; then
        log_error "k3s failed to start within expected time"
        exit 1
    fi
    
    # Create kubectl alias
    echo 'alias kubectl="sudo k3s kubectl"' >> ~/.bashrc
    source ~/.bashrc
    
    log_success "k3s installed successfully"
}

# Clone project repository
clone_project() {
    log_header "Cloning project repository..."
    
    local project_dir="/opt/california-climate-model"
    
    # Remove existing directory if it exists
    if [[ -d "$project_dir" ]]; then
        log_info "Removing existing project directory..."
        sudo rm -rf "$project_dir"
    fi
    
    # Clone repository
    log_info "Cloning repository from $GITHUB_REPO..."
    sudo git clone "$GITHUB_REPO" "$project_dir"
    
    # Set ownership
    sudo chown -R $USER:$USER "$project_dir"
    
    # Navigate to project directory
    cd "$project_dir"
    
    log_success "Project cloned successfully"
}

# Build Docker image
build_docker_image() {
    log_header "Building Docker image..."
    
    # Check if Dockerfile exists
    if [[ ! -f "Dockerfile" ]]; then
        log_error "Dockerfile not found in project directory"
        exit 1
    fi
    
    # Build image
    log_info "Building Docker image..."
    docker build -t california-climate-model:latest .
    
    # Tag for k3s
    docker tag california-climate-model:latest localhost:5000/california-climate-model:latest
    
    # Import into k3s
    log_info "Importing image into k3s..."
    sudo k3s ctr images import <(docker save california-climate-model:latest)
    
    log_success "Docker image built and imported successfully"
}

# Deploy Longhorn storage
deploy_longhorn() {
    log_header "Deploying Longhorn storage..."
    
    # Apply Longhorn manifests
    log_info "Applying Longhorn manifests..."
    sudo k3s kubectl apply -f proxmox/storage/longhorn.yaml
    
    # Wait for Longhorn to be ready
    log_info "Waiting for Longhorn to be ready..."
    sudo k3s kubectl wait --for=condition=available --timeout=300s deployment/longhorn-manager -n longhorn-system || {
        log_warning "Longhorn deployment timeout, continuing..."
    }
    
    log_success "Longhorn deployed successfully"
}

# Deploy MetalLB
deploy_metallb() {
    log_header "Deploying MetalLB load balancer..."
    
    # Apply MetalLB manifests
    log_info "Applying MetalLB manifests..."
    sudo k3s kubectl apply -f proxmox/networking/metallb.yaml
    
    # Wait for MetalLB to be ready
    log_info "Waiting for MetalLB to be ready..."
    sudo k3s kubectl wait --for=condition=available --timeout=300s deployment/metallb-controller -n metallb-system || {
        log_warning "MetalLB deployment timeout, continuing..."
    }
    
    log_success "MetalLB deployed successfully"
}

# Deploy application
deploy_application() {
    log_header "Deploying California Climate Model..."
    
    # Make deployment script executable
    chmod +x proxmox/deploy-proxmox.sh
    
    # Run deployment script
    log_info "Running deployment script..."
    CCM_LOCAL_K3S=1 ./proxmox/deploy-proxmox.sh
    
    log_success "Application deployed successfully"
}

# Configure firewall
configure_firewall() {
    log_header "Configuring firewall..."
    
    # Check if ufw is available
    if command -v ufw &> /dev/null; then
        log_info "Configuring UFW firewall..."
        
        # Allow SSH
        sudo ufw allow ssh
        
        # Allow k3s API
        sudo ufw allow 6443/tcp
        
        # Allow MetalLB range
        sudo ufw allow from 192.168.1.240/28
        
        # Allow HTTP/HTTPS
        sudo ufw allow 80/tcp
        sudo ufw allow 443/tcp
        
        # Enable firewall
        sudo ufw --force enable
        
        log_success "Firewall configured"
    else
        log_warning "UFW not available, skipping firewall configuration"
    fi
}

# Setup monitoring
setup_monitoring() {
    log_header "Setting up monitoring..."
    
    # Install htop for system monitoring
    sudo apt install -y htop
    
    # Create monitoring script
    cat > /opt/monitor-cluster.sh << 'EOF'
#!/bin/bash

echo "=== California Climate Model Cluster Status ==="
echo ""

echo "=== Node Status ==="
sudo k3s kubectl get nodes -o wide
echo ""

echo "=== Pod Status ==="
sudo k3s kubectl get pods -n climate-model -o wide
echo ""

echo "=== Service Status ==="
sudo k3s kubectl get services -n climate-model
echo ""

echo "=== Storage Status ==="
sudo k3s kubectl get pvc -n climate-model
echo ""

echo "=== Resource Usage ==="
sudo k3s kubectl top nodes
echo ""
sudo k3s kubectl top pods -n climate-model
echo ""

echo "=== System Resources ==="
free -h
echo ""
df -h /
echo ""

echo "=== Docker Status ==="
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo ""

echo "=== k3s Status ==="
sudo systemctl status k3s --no-pager -l
EOF
    
    chmod +x /opt/monitor-cluster.sh
    
    log_success "Monitoring setup completed"
}

# Print access information
print_access_info() {
    log_header "Access Information"
    echo ""
    
    # Get cluster info
    local cluster_ip=$(hostname -I | awk '{print $1}')
    
    echo -e "${GREEN}=== California Climate Model Access ===${NC}"
    echo ""
    echo "Cluster IP: $cluster_ip"
    echo ""
    
    # Get service information
    echo -e "${BLUE}=== Services ===${NC}"
    sudo k3s kubectl get services -n climate-model
    
    echo ""
    echo -e "${BLUE}=== Access URLs ===${NC}"
    echo "API Server: http://$cluster_ip:8000"
    echo "Grafana: http://$cluster_ip:3000"
    echo "Prometheus: http://$cluster_ip:9090"
    echo "Flower: http://$cluster_ip:5555"
    echo "Longhorn UI: http://$cluster_ip:8080"
    
    echo ""
    echo -e "${BLUE}=== Health Checks ===${NC}"
    echo "API Health: curl http://$cluster_ip:8000/health/"
    echo "Detailed Health: curl http://$cluster_ip:8000/health/detailed"
    
    echo ""
    echo -e "${BLUE}=== Useful Commands ===${NC}"
    echo "Monitor cluster: /opt/monitor-cluster.sh"
    echo "View logs: sudo k3s kubectl logs -f deployment/climate-api -n climate-model"
    echo "Scale workers: sudo k3s kubectl scale deployment climate-workers --replicas=3 -n climate-model"
    echo "Check storage: sudo k3s kubectl get pvc -n climate-model"
    echo "Restart services: sudo k3s kubectl rollout restart deployment -n climate-model"
    
    echo ""
    echo -e "${BLUE}=== Troubleshooting ===${NC}"
    echo "Check pod status: sudo k3s kubectl get pods -n climate-model"
    echo "Describe pod: sudo k3s kubectl describe pod <pod-name> -n climate-model"
    echo "View events: sudo k3s kubectl get events -n climate-model --sort-by='.lastTimestamp'"
    echo "Check logs: sudo k3s kubectl logs <pod-name> -n climate-model"
    
    echo ""
    echo -e "${GREEN}=== Installation Complete! ===${NC}"
    echo "The California Climate Model is now running on your Proxmox k3s cluster."
    echo "You can access the services using the URLs above."
    echo ""
    echo "For more information, see the documentation in the proxmox/ directory."
}

# Main installation function
main() {
    print_banner
    
    log_info "Starting installation of California Climate Model on Proxmox k3s..."
    echo ""
    
    # Check if running as root
    check_root
    
    # Check system requirements
    check_requirements
    echo ""
    
    # Install dependencies
    install_dependencies
    echo ""
    
    # Install Docker
    install_docker
    echo ""
    
    # Install k3s
    install_k3s
    echo ""
    
    # Clone project
    clone_project
    echo ""
    
    # Build Docker image
    build_docker_image
    echo ""
    
    # Deploy Longhorn
    deploy_longhorn
    echo ""
    
    # Deploy MetalLB
    deploy_metallb
    echo ""
    
    # Deploy application
    deploy_application
    echo ""
    
    # Configure firewall
    configure_firewall
    echo ""
    
    # Setup monitoring
    setup_monitoring
    echo ""
    
    # Print access information
    print_access_info
    
    log_success "Installation completed successfully!"
}

# Run main function
main "$@"
