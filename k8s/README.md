# Kubernetes and Proxmox credentials

Both deploy scripts check for a Secret named `climate-model-secrets` in the
`climate-model` namespace. They require read access and two nonempty keys.
Deployment never creates or updates this Secret. The empty `secrets.yaml` is
intentional. Namespace deletion during uninstall removes the Secret, so keep
a protected copy in your secret manager.

## New cluster

From the repository root, verify your cluster context and create the namespace.
On a local K3s server substitute `sudo k3s kubectl` for `kubectl`. On a fresh
interactive Proxmox install, complete these steps in another terminal when
prompted. Unattended deployments require credentials in advance.

```sh
kubectl config current-context
kubectl apply -f k8s/namespace.yaml
```

Have your secret manager provision the Secret directly or supply two independent
random passwords in private files outside the checkout (mode 0600, no trailing
newline). Use `postgres-password` for the PostgreSQL role `climate` and
`grafana-admin-password` for the initial Grafana administrator. To provision
from files, use the following create-only command. It fails if a Secret exists.

```sh
kubectl create secret generic climate-model-secrets -n climate-model \
  --from-file=postgres-password=/run/secrets/postgres-password \
  --from-file=grafana-admin-password=/run/secrets/grafana-admin-password
```

Keep the values out of shell arguments, logs, manifests and source control.
Restrict Kubernetes Secret access and enable encryption at rest.

## Existing cluster

1. Back up the databases and credentials. Preserve existing Secret keys.
   If only the Grafana key is missing, add it with your secret manager.
   Do not delete the Secret or replace the PostgreSQL password by accident.
2. Rotate any credentials previously shipped with the project before exposing
   the services. Schedule a maintenance window. Existing PostgreSQL volumes
   retain the actual role password when the Secret changes. Use an authorized
   interactive `psql` session and `\password climate` to rotate it securely.
   Synchronize `postgres-password` with that role through the secret manager.
   For a persistent Grafana installation, change the administrator password
   through Grafana over a protected connection and update its Secret key too.
3. Deploy an application image that supports `POSTGRES_PASSWORD` alongside the
   password-free `DATABASE_URL`. Restart any unchanged deployments that
   consume rotated keys so they reload the environment. Verify database
   connectivity and Grafana login before restoring traffic.

## Deploy

Run `bash k8s/deploy.sh` or `bash proxmox/deploy-proxmox.sh` with a configured
kubectl context. On a local K3s server, the Proxmox installer uses
`CCM_LOCAL_K3S=1 bash proxmox/deploy-proxmox.sh` to run kubectl through sudo.
If the check fails, verify read permissions and both keys before retrying.
