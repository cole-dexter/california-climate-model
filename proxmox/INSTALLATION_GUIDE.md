# California Climate Model - Proxmox Installation Guide

**Required before application deployment.** [Install and verify Longhorn](../docs/deployment-3.5.md#proxmox-and-k3s). [Provision the database and Grafana credentials](../k8s/README.md) on your cluster, including when upgrading. On a new K3s host the installer checks for this Secret after creating the namespace.

This guide will walk you through installing the California Climate Model on your Proxmox k3s cluster using the automated scripts.

## 🚀 Quick Installation (Recommended)

### Step 1: Download the Scripts
```bash
# Clone the repository
git clone https://github.com/cole-dexter/california-climate-model.git
cd california-climate-model/proxmox
```

### Step 2: Run the Quick Setup
```bash
# Make the script executable and run it
chmod +x quick-setup.sh
./quick-setup.sh
```

### Step 3: Choose Installation Option
The script will present you with several options:

1. **Full Installation** (Recommended for new systems)
   - Installs k3s and Docker. Requires separately managed Longhorn.
   - Clones project from GitHub
   - Deploys complete application stack
   - Sets up monitoring and firewall

2. **Quick Installation** (k3s already installed)
   - Assumes k3s and Docker are ready
   - Clones project and deploys application
   - Skips system dependency installation

3. **Application Only** (k3s and project ready)
   - Just deploys the application stack
   - Fastest option for development

4. **Show System Status**
   - Check what's already installed
   - Show cluster status

### Step 4: Access Your Application
Once installation is complete, you'll see access information like:

```
=== California Climate Model Access ===

Cluster IP: 192.168.1.100

API Server: http://192.168.1.100:8000
Grafana: http://192.168.1.100:3000
Prometheus: http://192.168.1.100:9090
Flower: http://192.168.1.100:5555
Longhorn UI: sudo k3s kubectl port-forward svc/longhorn-frontend 8080:80 -n longhorn-system

Health Check: curl http://192.168.1.100:8000/health/
```

## 🔧 Manual Installation

If you prefer to run the installation manually:

### Option 1: Full Automated Installation
```bash
chmod +x install-california-climate-model.sh
./install-california-climate-model.sh
```

### Option 2: Step-by-Step Installation
```bash
# 1. Deploy infrastructure
chmod +x deploy-proxmox.sh
./deploy-proxmox.sh

# 2. Check status
/opt/monitor-cluster.sh
```

## 📋 Prerequisites

### System Requirements
- **OS**: Ubuntu 20.04+ or Debian 11+
- **RAM**: Minimum 4GB (8GB+ recommended)
- **Storage**: Minimum 20GB free space
- **Network**: Internet connectivity
- **Access**: Sudo privileges

### Proxmox Requirements
- **Proxmox VE**: 7.0+ (optional, but recommended)
- **VM/LXC**: At least 4GB RAM, 2 CPU cores
- **Network**: Bridge network configuration

## 🔍 Verification

### Check Installation Status
```bash
# Run the monitoring script
/opt/monitor-cluster.sh

# Check pod status
sudo k3s kubectl get pods -n climate-model

# Check services
sudo k3s kubectl get services -n climate-model
```

### Test API Endpoints
```bash
# Health check
curl http://<cluster-ip>:8000/health/

# Detailed health
curl http://<cluster-ip>:8000/health/detailed

# API documentation
curl http://<cluster-ip>:8000/docs
```

## 🛠️ Configuration

### Customize Installation
Edit the script variables at the top of `install-california-climate-model.sh`:

```bash
# Script configuration
GITHUB_REPO="https://github.com/cole-dexter/california-climate-model.git"
K3S_VERSION="v1.28.5+k3s1"
METALLB_VERSION="v0.13.12"
```

### Network Configuration
Edit `proxmox/networking/metallb.yaml` to change the IP range:

```yaml
data:
  config: |
    address-pools:
    - name: default
      protocol: layer2
      addresses:
      - 192.168.1.240-192.168.1.250  # Change this range
```

### Resource Limits
Edit the Kubernetes manifests in the `proxmox/` directory to adjust resource limits.

## 🔧 Troubleshooting

### Common Issues

1. **k3s not starting**
   ```bash
   sudo systemctl status k3s
   sudo journalctl -u k3s -f
   ```

2. **Docker permission issues**
   ```bash
   sudo usermod -aG docker $USER
   newgrp docker
   ```

3. **MetalLB not assigning IPs**
   ```bash
   sudo k3s kubectl get configmap -n metallb-system
   sudo k3s kubectl describe configmap -n metallb-system
   ```

4. **Longhorn not ready**
   ```bash
   sudo k3s kubectl get pods -n longhorn-system
   sudo k3s kubectl describe pod -n longhorn-system
   ```

### Get Help
- Check `troubleshooting.md` for detailed solutions
- Review logs: `sudo k3s kubectl logs <pod-name> -n climate-model`
- Check system resources: `htop`, `df -h`, `free -h`

## 🗑️ Uninstallation

### Complete Removal
```bash
chmod +x uninstall-california-climate-model.sh
./uninstall-california-climate-model.sh
```

### Application Only
```bash
chmod +x undeploy-proxmox.sh
./undeploy-proxmox.sh
```

## 📊 Monitoring

### Built-in Monitoring
- **Prometheus**: Metrics collection at `:9090`
- **Grafana**: Dashboards at `:3000`
- **Node Exporter**: Host metrics
- **Custom Metrics**: Application-specific metrics

### Monitoring Commands
```bash
# View cluster status
/opt/monitor-cluster.sh

# View pod logs
sudo k3s kubectl logs -f deployment/climate-api -n climate-model

# Check resource usage
sudo k3s kubectl top nodes
sudo k3s kubectl top pods -n climate-model
```

## 🔄 Updates

### Update Application
```bash
# Pull latest changes
cd /opt/california-climate-model
git pull origin main

# Rebuild on every eligible node, then deploy from the server
source proxmox/application-image.sh
build_local_image
CCM_LOCAL_K3S=1 bash proxmox/deploy-proxmox.sh
# A reused image tag needs a new rollout to replace existing pods.
sudo k3s kubectl rollout restart -n climate-model deployment/climate-api deployment/climate-beat \
  deployment/climate-flower deployment/climate-workers deployment/fire-risk-workers deployment/data-workers
```

### Update Scripts
```bash
# Pull latest scripts
git pull origin main

# Re-run installation if needed
./quick-setup.sh
```

## 📚 Additional Resources

- **Main README**: `../README.md`
- **Scripts Documentation**: `SCRIPTS_README.md`
- **Proxmox Setup**: `proxmox-setup.md`
- **Troubleshooting**: `troubleshooting.md`
- **Deployment Summary**: `DEPLOYMENT_SUMMARY.md`

## 🆘 Support

If you encounter issues:

1. Check the troubleshooting guide
2. Review the logs
3. Verify system requirements
4. Check network connectivity
5. Ensure all prerequisites are met

For additional help, see the main project documentation or create an issue on GitHub.

## 🎉 Success!

Once installation is complete, you'll have:

- ✅ California Climate Model running on k3s
- ✅ Distributed storage with Longhorn
- ✅ Load balancing with MetalLB
- ✅ Monitoring with Prometheus and Grafana
- ✅ Firewall configuration
- ✅ Automated monitoring scripts

Enjoy using the California Climate Model! 🌤️🔥
