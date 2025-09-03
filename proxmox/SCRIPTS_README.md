# Proxmox Scripts for California Climate Model

This directory contains automated scripts for deploying the California Climate Model on a Proxmox k3s cluster. These scripts are designed to be similar to the popular tteck Proxmox helper scripts, providing a streamlined installation experience.

## Scripts Overview

### 1. `install-california-climate-model.sh` - Full Installation Script
**Purpose**: Complete automated installation of the California Climate Model on a fresh Proxmox system.

**What it does**:
- Checks system requirements (OS, memory, disk space)
- Installs system dependencies (curl, wget, git, jq, etc.)
- Installs Docker with official repository
- Installs k3s with optimized configuration
- Clones the project from GitHub
- Builds and imports Docker images
- Deploys Longhorn distributed storage
- Deploys MetalLB load balancer
- Deploys the complete application stack
- Configures firewall rules
- Sets up monitoring tools
- Provides access information

**Usage**:
```bash
# Make executable and run
chmod +x install-california-climate-model.sh
./install-california-climate-model.sh
```

**Requirements**:
- Ubuntu/Debian system
- At least 4GB RAM
- At least 20GB free disk space
- Internet connectivity
- Sudo privileges

### 2. `uninstall-california-climate-model.sh` - Complete Removal Script
**Purpose**: Safely removes all components of the California Climate Model from your system.

**What it does**:
- Removes the application and all Kubernetes resources
- Removes Longhorn storage system
- Removes MetalLB load balancer
- Removes project directory
- Cleans up Docker and k3s images
- Resets firewall rules
- Provides confirmation prompts for safety

**Usage**:
```bash
# Make executable and run
chmod +x uninstall-california-climate-model.sh
./uninstall-california-climate-model.sh
```

**Safety Features**:
- Confirmation prompts before deletion
- Preserves k3s and Docker (optional)
- Graceful error handling
- Detailed removal logging

### 3. `quick-setup.sh` - Interactive Setup Script
**Purpose**: Interactive script that provides multiple installation options based on your current system state.

**What it does**:
- Checks what's already installed
- Provides multiple installation paths
- Shows system status
- Guides you through the best installation option

**Usage**:
```bash
# Make executable and run
chmod +x quick-setup.sh
./quick-setup.sh
```

**Installation Options**:
1. **Full Installation**: Complete setup from scratch
2. **Quick Installation**: Assumes k3s and Docker are ready
3. **Application Only**: Just deploy the application
4. **Show System Status**: Check what's installed
5. **Exit**: Quit the script

### 4. `deploy-proxmox.sh` - Application Deployment Script
**Purpose**: Deploys only the application components (assumes infrastructure is ready).

**What it does**:
- Deploys Longhorn storage
- Deploys MetalLB load balancer
- Creates Proxmox-specific configuration
- Deploys databases (PostgreSQL, Redis)
- Deploys Celery components
- Deploys API server
- Deploys workers
- Deploys monitoring stack
- Provides access information

**Usage**:
```bash
# Make executable and run
chmod +x deploy-proxmox.sh
./deploy-proxmox.sh
```

### 5. `undeploy-proxmox.sh` - Application Removal Script
**Purpose**: Removes only the application components (preserves infrastructure).

**What it does**:
- Removes application namespace
- Removes all application resources
- Removes persistent volumes
- Cleans up services and ingress

**Usage**:
```bash
# Make executable and run
chmod +x undeploy-proxmox.sh
./undeploy-proxmox.sh
```

## Quick Start Guide

### For First-Time Users
1. **Download the scripts**:
   ```bash
   # Clone the repository
   git clone https://github.com/coled/california-climate-model.git
   cd california-climate-model/proxmox
   ```

2. **Run the quick setup**:
   ```bash
   chmod +x quick-setup.sh
   ./quick-setup.sh
   ```

3. **Choose option 1** (Full Installation) for a complete setup

### For Users with Existing k3s
1. **Run the quick setup**:
   ```bash
   chmod +x quick-setup.sh
   ./quick-setup.sh
   ```

2. **Choose option 2** (Quick Installation) to skip system setup

### For Development/Testing
1. **Run the quick setup**:
   ```bash
   chmod +x quick-setup.sh
   ./quick-setup.sh
   ```

2. **Choose option 3** (Application Only) for fastest deployment

## Configuration

### Environment Variables
The scripts use the following key configuration:

- **GITHUB_REPO**: Project repository URL
- **K3S_VERSION**: k3s version to install
- **LONGHORN_VERSION**: Longhorn storage version
- **METALLB_VERSION**: MetalLB load balancer version

### Customization
You can customize the installation by modifying:

1. **Script variables** at the top of each script
2. **Kubernetes manifests** in the `proxmox/` directory
3. **Configuration files** like `configmap-proxmox.yaml`

## Network Configuration

### Default Ports
- **API Server**: 8000
- **Grafana**: 3000
- **Prometheus**: 9090
- **Flower**: 5555
- **Longhorn UI**: 8080

### MetalLB IP Range
Default IP range: `192.168.1.240-192.168.1.250`

To change this, edit `proxmox/networking/metallb.yaml`:
```yaml
data:
  config: |
    address-pools:
    - name: default
      protocol: layer2
      addresses:
      - 192.168.1.240-192.168.1.250  # Change this range
```

## Storage Configuration

### Longhorn Storage
- **Default Storage Class**: `longhorn`
- **Replication Factor**: 2 (for high availability)
- **Backup Enabled**: Yes

### Persistent Volumes
- **PostgreSQL**: 10Gi
- **Redis**: 2Gi
- **Prometheus**: 5Gi
- **Grafana**: 2Gi

## Monitoring

### Built-in Monitoring
- **Prometheus**: Metrics collection
- **Grafana**: Visualization dashboards
- **Node Exporter**: Host metrics
- **Custom Metrics**: Application-specific metrics

### Access Monitoring
```bash
# View cluster status
/opt/monitor-cluster.sh

# View pod logs
sudo k3s kubectl logs -f deployment/climate-api -n climate-model

# Check resource usage
sudo k3s kubectl top nodes
sudo k3s kubectl top pods -n climate-model
```

## Troubleshooting

### Common Issues

1. **k3s not starting**:
   ```bash
   sudo systemctl status k3s
   sudo journalctl -u k3s -f
   ```

2. **Docker permission issues**:
   ```bash
   sudo usermod -aG docker $USER
   newgrp docker
   ```

3. **MetalLB not assigning IPs**:
   ```bash
   sudo k3s kubectl get configmap -n metallb-system
   sudo k3s kubectl describe configmap -n metallb-system
   ```

4. **Longhorn not ready**:
   ```bash
   sudo k3s kubectl get pods -n longhorn-system
   sudo k3s kubectl describe pod -n longhorn-system
   ```

### Log Locations
- **k3s logs**: `sudo journalctl -u k3s`
- **Docker logs**: `docker logs <container-name>`
- **Application logs**: `sudo k3s kubectl logs <pod-name> -n climate-model`

## Security Considerations

### Firewall Rules
The scripts automatically configure UFW with:
- SSH access (port 22)
- k3s API (port 6443)
- HTTP/HTTPS (ports 80/443)
- MetalLB IP range

### Network Security
- Services are exposed via LoadBalancer (MetalLB)
- Ingress is configured with Traefik
- TLS termination is handled by Traefik

### Data Security
- Persistent volumes are encrypted by Longhorn
- Database passwords are stored in Kubernetes secrets
- API keys are managed via environment variables

## Performance Tuning

### Resource Limits
The scripts configure optimized resource limits for Proxmox:

- **API Server**: 512Mi memory, 500m CPU
- **Workers**: 256Mi memory, 200m CPU
- **PostgreSQL**: 512Mi memory, 500m CPU
- **Redis**: 256Mi memory, 200m CPU

### Scaling
To scale components:
```bash
# Scale API servers
sudo k3s kubectl scale deployment climate-api --replicas=3 -n climate-model

# Scale workers
sudo k3s kubectl scale deployment climate-workers --replicas=5 -n climate-model
```

## Backup and Recovery

### Longhorn Backups
Longhorn automatically creates backups of persistent volumes. To restore:

1. Access Longhorn UI: `http://<cluster-ip>:8080`
2. Navigate to Backups
3. Select the backup to restore
4. Click "Restore"

### Manual Backup
```bash
# Backup PostgreSQL
sudo k3s kubectl exec -it deployment/postgres -n climate-model -- pg_dump -U climate climate_model > backup.sql

# Backup Redis
sudo k3s kubectl exec -it deployment/redis -n climate-model -- redis-cli --rdb /data/backup.rdb
```

## Support

### Documentation
- **Main README**: `../README.md`
- **Proxmox Setup**: `proxmox-setup.md`
- **Troubleshooting**: `troubleshooting.md`
- **Deployment Summary**: `DEPLOYMENT_SUMMARY.md`

### Getting Help
1. Check the troubleshooting guide
2. Review the logs
3. Check system resources
4. Verify network connectivity
5. Ensure all prerequisites are met

## Contributing

To contribute to these scripts:

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly
5. Submit a pull request

## License

This project is licensed under the MIT License. See the main project README for details.
