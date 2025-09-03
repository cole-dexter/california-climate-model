# California Climate Model - Proxmox k3s Deployment Summary

## Overview

This document provides a complete summary of the California Climate Model deployment configuration for Proxmox k3s environments. The deployment has been optimized for resource-constrained environments while maintaining high availability and performance.

## Architecture

### Components

1. **k3s Cluster**: Lightweight Kubernetes distribution
2. **Longhorn**: Distributed block storage for persistent volumes
3. **MetalLB**: Load balancer for bare metal environments
4. **Traefik**: Ingress controller (built into k3s)
5. **Prometheus + Grafana**: Monitoring and visualization
6. **PostgreSQL**: Primary database
7. **Redis**: Message broker and caching
8. **Celery Workers**: Distributed task processing

### Resource Requirements

- **Minimum**: 3 nodes, 4GB RAM, 2 CPU cores per node
- **Recommended**: 3 nodes, 8GB RAM, 4 CPU cores per node
- **Storage**: 100GB+ per node for Longhorn storage

## Key Optimizations for Proxmox

### 1. Resource Constraints
- Reduced replica counts for all deployments
- Lower resource requests and limits
- Optimized worker concurrency settings
- Reduced simulation parameters for better performance

### 2. Storage Configuration
- Longhorn distributed storage for high availability
- Persistent volume claims for databases and monitoring
- Optimized storage classes for Proxmox environments

### 3. Networking
- MetalLB for external load balancing
- Traefik ingress for HTTP/HTTPS routing
- Optimized service configurations

### 4. Monitoring
- Reduced retention periods for Prometheus
- Optimized scrape intervals
- Node exporter for system metrics
- Grafana dashboards for visualization

## Deployment Files

### Core Configuration
- `configmap-proxmox.yaml`: Proxmox-specific configuration
- `api-proxmox.yaml`: API server deployment
- `workers-proxmox.yaml`: Celery workers deployment
- `database-proxmox.yaml`: PostgreSQL and Redis deployment

### Infrastructure
- `storage/longhorn.yaml`: Distributed storage system
- `networking/metallb.yaml`: Load balancer configuration
- `monitoring-proxmox.yaml`: Monitoring stack

### Scripts
- `deploy-proxmox.sh`: Automated deployment script
- `undeploy-proxmox.sh`: Cleanup script

## Quick Start

1. **Set up k3s cluster** (see `proxmox-setup.md`)
2. **Deploy the application**:
   ```bash
   cd proxmox
   ./deploy-proxmox.sh
   ```
3. **Access services**:
   - API: http://<loadbalancer-ip>:8000
   - Grafana: http://<loadbalancer-ip>:3000
   - Prometheus: http://<loadbalancer-ip>:9090

## Configuration Highlights

### API Configuration
- 2 replicas (reduced from 4)
- 512MB memory limit (reduced from 1GB)
- Optimized worker count

### Worker Configuration
- 2 climate workers (reduced from 4)
- 2 fire risk workers (reduced from 3)
- 1 data worker (reduced from 2)
- Reduced concurrency per worker

### Database Configuration
- Single PostgreSQL instance with persistent storage
- Single Redis instance with persistent storage
- Optimized memory limits

### Monitoring Configuration
- 7-day retention for Prometheus (reduced from 200h)
- Optimized scrape intervals
- Single instance deployments

## Network Configuration

### Load Balancer IPs
- API: 192.168.1.240 (example)
- Grafana: 192.168.1.241 (example)
- Prometheus: 192.168.1.242 (example)

### Ports
- API: 8000
- Grafana: 3000
- Prometheus: 9090
- Flower: 5555
- Longhorn UI: 8080

## Storage Configuration

### Persistent Volumes
- PostgreSQL: 10GB
- Redis: 2GB
- Prometheus: 5GB
- Grafana: 2GB

### Storage Class
- Longhorn with 2 replicas
- ext4 filesystem
- Immediate volume binding

## Security Considerations

### Network Security
- Private network for cluster communication
- TLS for all external communications
- Network policies for pod isolation

### Access Control
- RBAC for Kubernetes resources
- Secrets management for sensitive data
- Regular security updates

## Monitoring and Alerting

### Metrics
- Node metrics via node exporter
- Application metrics via custom exporters
- Kubernetes metrics via kube-state-metrics

### Dashboards
- Cluster overview
- Application performance
- Storage metrics
- Resource usage

### Alerting
- High resource usage
- Pod failures
- Storage issues
- Network problems

## Backup and Recovery

### Backup Strategy
- Longhorn snapshots
- Configuration backups
- Database dumps
- Cluster state backups

### Recovery Process
- Restore from snapshots
- Redeploy applications
- Verify functionality

## Troubleshooting

### Common Issues
1. Longhorn storage problems
2. MetalLB IP allocation
3. Resource constraints
4. Network connectivity
5. Database connection issues

### Debug Commands
```bash
# Check cluster status
kubectl get nodes
kubectl get pods -n climate-model

# Check storage
kubectl get pvc -n climate-model
kubectl get pv

# Check services
kubectl get svc -n climate-model

# Check logs
kubectl logs -f deployment/climate-api -n climate-model
```

## Performance Tuning

### For Proxmox Environments
1. Use SSD storage for better I/O
2. Allocate sufficient RAM (8GB+ per node)
3. Enable CPU overcommit if needed
4. Use dedicated network for cluster communication

### Application Tuning
1. Adjust worker concurrency based on resources
2. Optimize simulation parameters
3. Monitor resource usage
4. Scale based on demand

## Maintenance

### Regular Tasks
1. Update k3s and applications
2. Monitor resource usage
3. Check storage utilization
4. Review logs and metrics
5. Perform backups

### Scaling
```bash
# Scale workers
kubectl scale deployment climate-workers --replicas=3 -n climate-model

# Scale API
kubectl scale deployment climate-api --replicas=3 -n climate-model
```

## Support

### Documentation
- `proxmox-setup.md`: Detailed setup instructions
- `troubleshooting.md`: Common issues and solutions
- `README.md`: General project documentation

### Getting Help
1. Check logs for error messages
2. Review troubleshooting guide
3. Check GitHub issues
4. Consult Proxmox community

## Conclusion

The California Climate Model is now fully configured for deployment on Proxmox k3s environments. The configuration provides:

- **High Availability**: Distributed storage and multiple replicas
- **Scalability**: Easy horizontal scaling of components
- **Monitoring**: Comprehensive monitoring and alerting
- **Security**: Proper network isolation and access control
- **Performance**: Optimized for Proxmox resource constraints

The deployment is production-ready and can be easily customized for specific requirements.
