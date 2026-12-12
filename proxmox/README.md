# Proxmox k3s Deployment Guide

**Required before application deployment.** [Install and verify Longhorn](../docs/deployment-3.5.md#proxmox-and-k3s). [Provision the database and Grafana credentials](../k8s/README.md) on your cluster, including when upgrading. On a new K3s host the installer checks for this Secret after creating the namespace.

This directory contains configurations and scripts for deploying the California Climate Model on k3s within a Proxmox environment.

## Prerequisites

- Proxmox VE 7.0+ with k3s cluster
- At least 3 nodes (1 master, 2 workers recommended)
- Minimum 8GB RAM per node, 4 CPU cores
- 100GB+ storage per node
- Network connectivity between nodes

## Architecture

The deployment uses:
- **k3s**: Lightweight Kubernetes distribution
- **Longhorn**: Distributed block storage for persistent volumes
- **Traefik**: Ingress controller (built into k3s)
- **MetalLB**: Load balancer for bare metal
- **Prometheus + Grafana**: Monitoring stack

## Quick Start

1. **Prepare Proxmox nodes**
   ```bash
   # On each node, ensure k3s is installed and running
   curl -sfL https://get.k3s.io | sh -
   ```

2. **Verify storage** using the [Longhorn prerequisites](../docs/deployment-3.5.md#proxmox-and-k3s).

3. **Deploy the application**
   ```bash
   ./deploy-proxmox.sh
   ```

4. **Access services**
   - API: http://your-proxmox-ip:30080
   - Grafana: http://your-proxmox-ip:30300
   - Prometheus: http://your-proxmox-ip:30900

## Configuration

Edit `configmap-proxmox.yaml` to customize:
- Resource limits
- Storage classes
- Network settings
- Monitoring endpoints

## Monitoring

The deployment includes comprehensive monitoring:
- Node metrics via Prometheus
- Application metrics via custom exporters
- Grafana dashboards for visualization
- Alerting rules for critical issues

## Troubleshooting

See `troubleshooting.md` for common issues and solutions.
