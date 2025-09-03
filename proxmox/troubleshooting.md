# Proxmox k3s Troubleshooting Guide

## Common Issues and Solutions

### 1. Longhorn Storage Issues

**Problem**: Longhorn pods are not starting or storage is not available.

**Solutions**:
```bash
# Check Longhorn status
kubectl get pods -n longhorn-system

# Check Longhorn logs
kubectl logs -f deployment/longhorn-manager -n longhorn-system

# Verify node labels
kubectl get nodes --show-labels

# Add required labels if missing
kubectl label nodes <node-name> node.longhorn.io/create-default-disk=true
```

**Common fixes**:
- Ensure nodes have sufficient disk space (at least 10GB free)
- Check that nodes are labeled correctly
- Verify that the Longhorn engine image is compatible with your k3s version

### 2. MetalLB Load Balancer Issues

**Problem**: Services are not getting external IPs or are stuck in "pending" state.

**Solutions**:
```bash
# Check MetalLB status
kubectl get pods -n metallb-system

# Check MetalLB configuration
kubectl get configmap metallb-config -n metallb-system -o yaml

# Verify IP pool configuration
kubectl describe configmap metallb-config -n metallb-system
```

**Common fixes**:
- Ensure the IP range in MetalLB config doesn't conflict with your network
- Check that the IP range is available and not in use
- Verify that nodes can reach the IP range

### 3. Resource Constraints

**Problem**: Pods are being evicted or failing to start due to resource limits.

**Solutions**:
```bash
# Check node resources
kubectl top nodes

# Check pod resources
kubectl top pods -n climate-model

# Check pod events
kubectl get events -n climate-model --sort-by='.lastTimestamp'

# Scale down if needed
kubectl scale deployment climate-workers --replicas=1 -n climate-model
```

**Common fixes**:
- Reduce replica counts in deployment files
- Lower resource requests and limits
- Add more nodes to the cluster
- Enable swap on nodes (not recommended for production)

### 4. Database Connection Issues

**Problem**: Applications cannot connect to PostgreSQL or Redis.

**Solutions**:
```bash
# Check database pods
kubectl get pods -n climate-model | grep -E "(postgres|redis)"

# Check database logs
kubectl logs -f deployment/postgres -n climate-model
kubectl logs -f deployment/redis -n climate-model

# Test database connectivity
kubectl exec -it deployment/postgres -n climate-model -- psql -U climate -d climate_model -c "SELECT 1;"
```

**Common fixes**:
- Ensure persistent volumes are properly mounted
- Check that database credentials are correct in secrets
- Verify that the database initialization completed successfully

### 5. API Health Check Failures

**Problem**: API health checks are failing or returning errors.

**Solutions**:
```bash
# Check API pod status
kubectl get pods -n climate-model | grep climate-api

# Check API logs
kubectl logs -f deployment/climate-api -n climate-model

# Test API directly
kubectl port-forward svc/climate-api-service 8000:8000 -n climate-model
curl http://localhost:8000/health/
```

**Common fixes**:
- Ensure all dependencies (Redis, PostgreSQL) are running
- Check that the API can connect to external services
- Verify that the health check endpoints are responding

### 6. Monitoring Issues

**Problem**: Prometheus or Grafana are not working properly.

**Solutions**:
```bash
# Check monitoring pods
kubectl get pods -n climate-model | grep -E "(prometheus|grafana)"

# Check Prometheus targets
kubectl port-forward svc/prometheus-service 9090:9090 -n climate-model
# Open http://localhost:9090/targets

# Check Grafana datasources
kubectl port-forward svc/grafana-service 3000:3000 -n climate-model
# Open http://localhost:3000 (admin/admin)
```

**Common fixes**:
- Ensure Prometheus can scrape all targets
- Check that Grafana datasources are configured correctly
- Verify that metrics endpoints are accessible

### 7. Worker Task Failures

**Problem**: Celery workers are not processing tasks or are failing.

**Solutions**:
```bash
# Check worker pods
kubectl get pods -n climate-model | grep worker

# Check worker logs
kubectl logs -f deployment/climate-workers -n climate-model

# Check Celery status
kubectl port-forward svc/climate-flower-service 5555:5555 -n climate-model
# Open http://localhost:5555
```

**Common fixes**:
- Ensure Redis is accessible from workers
- Check that workers have sufficient resources
- Verify that task queues are properly configured

### 8. Network Connectivity Issues

**Problem**: Services cannot communicate with each other.

**Solutions**:
```bash
# Check service endpoints
kubectl get endpoints -n climate-model

# Test service connectivity
kubectl run test-pod --image=busybox --rm -it -- nslookup climate-api-service.climate-model.svc.cluster.local

# Check network policies
kubectl get networkpolicies -n climate-model
```

**Common fixes**:
- Ensure services are properly configured
- Check that DNS resolution is working
- Verify that network policies allow communication

### 9. Persistent Volume Issues

**Problem**: PVCs are stuck in "pending" state or cannot be bound.

**Solutions**:
```bash
# Check PVC status
kubectl get pvc -n climate-model

# Check PV status
kubectl get pv

# Check storage class
kubectl get storageclass

# Check Longhorn volumes
kubectl get volumes -n longhorn-system
```

**Common fixes**:
- Ensure Longhorn is properly installed and running
- Check that nodes have sufficient storage
- Verify that the storage class is correctly configured

### 10. k3s Cluster Issues

**Problem**: k3s cluster is not functioning properly.

**Solutions**:
```bash
# Check cluster status
kubectl cluster-info

# Check node status
kubectl get nodes

# Check k3s service
sudo systemctl status k3s

# Check k3s logs
sudo journalctl -u k3s -f
```

**Common fixes**:
- Restart k3s service: `sudo systemctl restart k3s`
- Check that all nodes can communicate
- Verify that the cluster has a quorum

## Useful Debugging Commands

```bash
# Get all resources in namespace
kubectl get all -n climate-model

# Describe a resource
kubectl describe pod <pod-name> -n climate-model

# Get resource usage
kubectl top nodes
kubectl top pods -n climate-model

# Check events
kubectl get events -n climate-model --sort-by='.lastTimestamp'

# Port forward for testing
kubectl port-forward svc/<service-name> <local-port>:<service-port> -n climate-model

# Execute commands in pods
kubectl exec -it <pod-name> -n climate-model -- /bin/bash

# View logs with timestamps
kubectl logs -f <pod-name> -n climate-model --timestamps
```

## Performance Optimization

### For Proxmox Environments

1. **Resource Allocation**:
   - Allocate at least 4GB RAM per k3s node
   - Use SSD storage for better I/O performance
   - Enable CPU and memory overcommit if needed

2. **Storage Optimization**:
   - Use Longhorn with local storage for better performance
   - Configure appropriate replica counts (2-3 for HA)
   - Monitor storage usage and clean up old data

3. **Network Optimization**:
   - Use dedicated network for k3s cluster communication
   - Configure appropriate MTU sizes
   - Use MetalLB with a dedicated IP range

4. **Monitoring**:
   - Set up proper monitoring and alerting
   - Monitor resource usage and scale accordingly
   - Use Grafana dashboards for visualization

## Getting Help

If you encounter issues not covered in this guide:

1. Check the application logs for specific error messages
2. Review the k3s and Longhorn documentation
3. Check the GitHub issues for known problems
4. Consider the Proxmox community forums for k3s-specific issues
