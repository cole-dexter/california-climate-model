# Deployment options for 3.5

## Docker Compose research overlay

The standard Compose deployment works without this overlay. To keep a disk cache across API container replacements and enable local [SMAP and MTBS layers](hazard-evidence.md), use the optional `docker-compose.research.yml`. The overlay changes only the API service. It requires two distinct, pre-existing host directories.

1. Configure the base stack's PostgreSQL and Grafana secrets as described in the [README](../README.md). Keep credentials outside both mount directories.
2. Choose absolute paths outside the checkout. The API runs as the image’s unprivileged `climate` user. On a Linux Docker host without user namespace remapping, the following commands set up new directories. For rootless Docker or user namespace remapping, grant the corresponding mapped host UID access instead.

```sh
export CLIMATE_CACHE_DIR=/srv/climate-private-cache
export CA_HAZARD_DATA_DIR=/srv/climate-hazard-inputs
export CLIMATE_COMPARISON_WORKERS=1
docker compose build api
api_uid=$(docker compose run --rm --no-deps --entrypoint id api -u)
sudo install -d -m 0700 -o "$api_uid" "$CLIMATE_CACHE_DIR"
sudo install -d -m 0755 "$CA_HAZARD_DATA_DIR"
```

3. Place readable hazard products in the input directory, or leave it empty for explicit missing-data states. Keep the variables in the shell or your private Compose environment. Verify and start from the project root.

```sh
docker compose -f docker-compose.yml -f docker-compose.research.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.research.yml up -d --build
```

The API sees the cache at `/var/cache/climate-model` and the read-only hazard files at `/mnt/hazard-data`. The cache contains public products that may reveal requested locations. Use local disk for SQLite locking. If writing fails, requests continue without disk caching. The cache does not hold prospective forecasts, which use the configured database. Incremental spread snapshots remain in memory per worker.

`CLIMATE_COMPARISON_WORKERS` controls the scenario comparison pool per API worker. The default of 1 runs comparisons serially. Values up to 4 increase memory and CPU demand. For a direct Python launch, export the variables in the process environment.

## Proxmox and K3s

Install [Longhorn](https://longhorn.io/docs/latest/deploy/install/) independently using a version compatible with your cluster. Follow the host prerequisites for every storage node. Configure capacity, replicas, encryption and backups before relying on the volumes. Existing installations should back up data and verify their storage before upgrading.

The deployment checks the `longhorn` storage class, `driver.longhorn.io` CSI registration, the volume CRD and readiness of the manager, CSI plugin and provisioner in `longhorn-system`. It stops on a failed check. On a new interactive local installation, provision Longhorn in a second terminal before retrying. The check requires permission to read those resources. A successful check does not establish free capacity or backup coverage.

[Provision the application Secret](../k8s/README.md), review the MetalLB address range for your network, then run the following from the checkout root with a configured kubectl context.

```sh
bash proxmox/deploy-proxmox.sh
kubectl get pvc,pods -n climate-model
```

Use `CCM_LOCAL_K3S=1 bash proxmox/deploy-proxmox.sh` for local sudo access. The Proxmox deployment uses `ghcr.io/cole-dexter/california-climate-model:latest` and `IfNotPresent` for all application workloads. Local installers build and import this image on the current node only. Other nodes need registry access or a matching preload. To preload from an identical checkout, run `source proxmox/application-image.sh && build_local_image` on each eligible node. Offline clusters also need the supporting service images available.

A cached `latest` tag can remain stale. Before upgrading, refresh the image on each node and roll out the application workloads, or use a reviewed immutable digest consistently across the manifests and image helper. Uninstalling the application can delete its namespace and volume claims. It leaves the independently managed Longhorn installation in place.
