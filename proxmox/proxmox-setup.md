# Proxmox k3s Setup Guide

**Required before application deployment.** [Install and verify Longhorn](../docs/deployment-3.5.md#proxmox-and-k3s). [Provision the database and Grafana credentials](../k8s/README.md) on your cluster, including when upgrading. On a new K3s host the installer checks for this Secret after creating the namespace.

This guide will help you set up a k3s cluster on Proxmox for deploying the California Climate Model.

## Prerequisites

- Proxmox VE 7.0 or later
- At least 3 nodes (1 master, 2 workers recommended)
- Minimum 8GB RAM per node, 4 CPU cores
- 100GB+ storage per node
- Network connectivity between nodes

## Option 1: k3s on Proxmox VMs

### Step 1: Create VMs

1. **Create VM Template**:
   - Download Ubuntu 22.04 LTS ISO
   - Create VM with:
     - 4 CPU cores
     - 8GB RAM
     - 100GB disk
     - 2 network interfaces (one for management, one for cluster)

2. **Install Ubuntu**:
   - Install Ubuntu 22.04 LTS
   - Update system: `sudo apt update && sudo apt upgrade -y`
   - Install required packages:
     ```bash
     sudo apt install -y curl wget git vim htop
     ```

3. **Clone VMs**:
   - Clone the template to create 3 VMs:
     - `k3s-master` (master node)
     - `k3s-worker-1` (worker node)
     - `k3s-worker-2` (worker node)

### Step 2: Configure Network

1. **Configure static IPs**:
   ```bash
   # Edit /etc/netplan/00-installer-config.yaml
   sudo nano /etc/netplan/00-installer-config.yaml
   ```

   Example configuration:
   ```yaml
   network:
     version: 2
     ethernets:
       enp0s3:  # Management interface
         dhcp4: true
       enp0s8:  # Cluster interface
         dhcp4: false
         addresses:
           - 192.168.100.10/24  # Master node
           # - 192.168.100.11/24  # Worker 1
           # - 192.168.100.12/24  # Worker 2
   ```

2. **Apply network configuration**:
   ```bash
   sudo netplan apply
   ```

### Step 3: Install k3s

1. **On Master Node**:
   ```bash
   # Install k3s server
   curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 600
   
   # Securely provision /var/lib/rancher/k3s/server/node-token on each worker
   # as /etc/rancher/k3s/join-token (root-owned, mode 0600).
   ```

2. **On Worker Nodes**:
   ```bash
   # Install k3s agent
   curl -sfL https://get.k3s.io | K3S_URL=https://192.168.100.10:6443 K3S_TOKEN_FILE=/etc/rancher/k3s/join-token sh -
   ```

3. **Verify Installation**:
   ```bash
   # On master node
   sudo kubectl get nodes
   ```

## Option 2: k3s on Proxmox LXC Containers

### Step 1: Create LXC Template

1. **Create LXC Container**:
   - Use Ubuntu 22.04 template
   - Allocate resources:
     - 4 CPU cores
     - 8GB RAM
     - 100GB disk
   - Enable features:
     - Nesting
     - FUSE
     - Keyctl
     - Mount

2. **Configure Container**:
   ```bash
   # Update system
   apt update && apt upgrade -y
   
   # Install required packages
   apt install -y curl wget git vim htop
   
   # Configure for k3s
   echo 'net.ipv4.ip_forward = 1' >> /etc/sysctl.conf
   echo 'net.bridge.bridge-nf-call-iptables = 1' >> /etc/sysctl.conf
   sysctl -p
   ```

3. **Create Template**:
   - Stop container
   - Right-click → Convert to template

### Step 2: Deploy k3s Cluster

1. **Clone Containers**:
   - Clone template to create 3 containers:
     - `k3s-master`
     - `k3s-worker-1`
     - `k3s-worker-2`

2. **Install k3s** (same as VM method):
   ```bash
   # Master node
   curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 600
   
   # Worker nodes
   curl -sfL https://get.k3s.io | K3S_URL=https://<master-ip>:6443 K3S_TOKEN_FILE=/etc/rancher/k3s/join-token sh -
   ```

## Option 3: k3s on Proxmox with Terraform

### Step 1: Install Terraform

```bash
# Install Terraform
wget https://releases.hashicorp.com/terraform/1.5.0/terraform_1.5.0_linux_amd64.zip
unzip terraform_1.5.0_linux_amd64.zip
sudo mv terraform /usr/local/bin/
```

### Step 2: Create Terraform Configuration

Create `terraform/main.tf`:
```hcl
terraform {
  required_providers {
    proxmox = {
      source  = "telmate/proxmox"
      version = "2.9.14"
    }
  }
}

provider "proxmox" {
  pm_api_url      = "https://your-proxmox-ip:8006/api2/json"
  pm_user         = "root@pam"
  # Supply PM_PASS through your credential manager.
  pm_tls_insecure = false
}

resource "proxmox_vm_qemu" "k3s-master" {
  name        = "k3s-master"
  target_node = "your-proxmox-node"
  clone       = "ubuntu-22.04-template"
  
  cores   = 4
  sockets = 1
  memory  = 8192
  
  disk {
    size    = "100G"
    storage = "local-lvm"
    type    = "scsi"
  }
  
  network {
    model  = "virtio"
    bridge = "vmbr0"
  }
  
  os_type = "cloud-init"
  
  ciuser     = "ubuntu"
  
  sshkeys = "your-ssh-public-key"
}

resource "proxmox_vm_qemu" "k3s-workers" {
  count       = 2
  name        = "k3s-worker-${count.index + 1}"
  target_node = "your-proxmox-node"
  clone       = "ubuntu-22.04-template"
  
  cores   = 4
  sockets = 1
  memory  = 8192
  
  disk {
    size    = "100G"
    storage = "local-lvm"
    type    = "scsi"
  }
  
  network {
    model  = "virtio"
    bridge = "vmbr0"
  }
  
  os_type = "cloud-init"
  
  ciuser     = "ubuntu"
  
  sshkeys = "your-ssh-public-key"
}
```

### Step 3: Deploy Infrastructure

```bash
cd terraform
terraform init
terraform plan
terraform apply
```

## Post-Installation Configuration

### Step 1: Configure kubectl

Use `sudo k3s kubectl` on the server or a securely provisioned, least-privilege kubeconfig on your workstation. Keep kubeconfig files private (mode 0600).

### Step 2: Verify Cluster

```bash
kubectl get nodes
kubectl get pods -A
```

### Step 3: Deploy California Climate Model

```bash
# Clone the repository
git clone <repository-url>
cd california-climate-model

# Deploy to k3s
cd proxmox
./deploy-proxmox.sh
```

## Network Configuration

### Firewall Rules

Configure Proxmox firewall to allow:
- k3s API server (6443)
- k3s agent communication (10250)
- MetalLB IP range
- Application ports (8000, 3000, 9090, 5555)

### Load Balancer Configuration

If using external load balancer:
```bash
# Configure HAProxy or similar
# Point to k3s master nodes
# Configure health checks
```

## Storage Configuration

### Longhorn Prerequisites

Ensure nodes have:
- Sufficient disk space (at least 10GB free)
- Proper labels for Longhorn
- Open iSCSI ports (3260)

### Configure Longhorn

```bash
# Label nodes for Longhorn
kubectl label nodes <node-name> node.longhorn.io/create-default-disk=true

# Check existing storage after installing Longhorn with its official installer
kubectl get storageclass longhorn
kubectl get csidriver driver.longhorn.io
```

## Monitoring Setup

### Node Exporter

```bash
# Deploy node exporter
kubectl apply -f monitoring-proxmox.yaml

# Verify metrics
kubectl port-forward svc/node-exporter-service 9100:9100 -n climate-model
curl http://localhost:9100/metrics
```

### Grafana Dashboards

1. Access Grafana: `http://<grafana-ip>:3000`
2. Use the Grafana administrator credentials stored in your secret manager.
3. Import dashboards for:
   - Kubernetes cluster monitoring
   - Application metrics
   - Longhorn storage metrics

## Backup and Recovery

### Backup Strategy

1. **Cluster State**:
   ```bash
   # Backup k3s data
   sudo tar -czf k3s-backup.tar.gz /var/lib/rancher/k3s/
   ```

2. **Application Data**:
   - Use Longhorn snapshots
   - Backup persistent volumes
   - Export application configurations

### Recovery Process

1. **Restore Cluster**:
   ```bash
   # Restore k3s data
   sudo tar -xzf k3s-backup.tar.gz -C /
   sudo systemctl restart k3s
   ```

2. **Restore Application**:
   ```bash
   # Redeploy application
   ./deploy-proxmox.sh
   ```

## Security Considerations

### Network Security

- Use private networks for cluster communication
- Implement network policies
- Use TLS for all communications
- Restrict access to management interfaces

### Access Control

- Use RBAC for Kubernetes
- Implement proper authentication
- Use secrets management
- Regular security updates

### Monitoring

- Monitor for security events
- Use audit logging
- Implement intrusion detection
- Regular security scans

## Troubleshooting

See `troubleshooting.md` for common issues and solutions.

## Performance Tuning

### k3s Optimization

```bash
# Optimize k3s for Proxmox
curl -sfL https://get.k3s.io | sh -s - \
  --disable traefik \
  --disable servicelb \
  --disable local-storage \
  --write-kubeconfig-mode 600
```

### Resource Optimization

- Use appropriate resource limits
- Monitor resource usage
- Scale based on demand
- Optimize storage performance

## Maintenance

### Regular Tasks

1. **Updates**:
   - Update k3s regularly
   - Update container images
   - Update Proxmox host

2. **Monitoring**:
   - Check cluster health
   - Monitor resource usage
   - Review logs

3. **Backup**:
   - Regular backups
   - Test recovery procedures
   - Document procedures
